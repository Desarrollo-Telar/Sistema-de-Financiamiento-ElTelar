import uuid
from datetime import date, datetime, time

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.response import Response

from apps.actividades.models import (
    DocumentoNotificacionCliente as ActividadDocumentoBoleta,
    NotificationCustomer,
)
from apps.actividades.utils import build_notificacion_especificaciones, log_user_action
from apps.financings.models import Payment
from apps.users.models import PermisoUsuario
from project.telegram_bot import send_telegram_boleta_movil
from scripts.notificaciones.creacion_notificacion import (
    creacion_notificacion_administrador_secretaria,
)
from .models import (
    CierreCajaCobrador,
    DocumentoNotificacionCliente,
    GestionCobro,
    OperacionIdempotente,
)

ROLES_SUPERVISOR = {"Administrador", "Programador", "Secretari@"}


def obtener_permisos_usuario_movil(user) -> list[str]:
    """
    Combina los códigos de `PermisoUsuario` del sistema con los permisos estándar
    esperados por la app móvil (`cobro.crear`, `boleta.subir`, etc.).
    """
    codigos = set(
        PermisoUsuario.objects.filter(user=user, permiso__estado=True)
        .values_list("permiso__codigo_permiso", flat=True)
    )

    role_name = getattr(getattr(user, "rol", None), "role_name", "") or ""
    # Todos los usuarios activos con acceso móvil pueden registrar cobros y subir boletas
    if getattr(user, "status", False):
        codigos.update({"cobro.crear", "boleta.subir", "cierre_caja.ver"})

    if getattr(user, "is_superuser", False) or role_name in ROLES_SUPERVISOR:
        codigos.update({"boleta.validar", "dispositivo.revocar"})

    return sorted(codigos)


def obtener_idempotency_key(request) -> uuid.UUID | None:
    raw = (
        request.headers.get("Idempotency-Key")
        or request.META.get("HTTP_IDEMPOTENCY_KEY")
        or ""
    ).strip()
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def buscar_respuesta_idempotente(request) -> Response | None:
    """Si la cabecera `Idempotency-Key` ya fue procesada para este usuario, devuelve la respuesta guardada."""
    key = obtener_idempotency_key(request)
    if key is None:
        return None

    existente = OperacionIdempotente.objects.filter(
        idempotency_key=key,
        usuario=request.user,
    ).first()
    if existente is None:
        return None

    return Response(existente.response_json, status=existente.status_code)


def guardar_respuesta_idempotente(request, status_code: int, payload: dict) -> None:
    """Almacena el resultado de una operación idempotente si se recibió `Idempotency-Key`."""
    key = obtener_idempotency_key(request)
    if key is None:
        return

    OperacionIdempotente.objects.get_or_create(
        idempotency_key=key,
        defaults={
            "usuario": request.user,
            "endpoint": request.path[:160],
            "status_code": status_code,
            "response_json": payload,
        },
    )


def recalcular_cierre_caja(cobrador, fecha: date | None = None) -> CierreCajaCobrador:
    """
    Recalcula y guarda el `CierreCajaCobrador` oficial del cobrador para `fecha`
    (por defecto hoy en la zona horaria de Guatemala).
    """
    tz = timezone.get_current_timezone()
    fecha_obj = fecha or timezone.localtime(timezone.now(), tz).date()

    inicio_dia = timezone.make_aware(datetime.combine(fecha_obj, time.min), tz)
    fin_dia = timezone.make_aware(datetime.combine(fecha_obj, time.max), tz)

    qs = GestionCobro.objects.filter(
        cobrador=cobrador,
        creado_local_at__range=(inicio_dia, fin_dia),
    )

    efectivo_sin_convertir = (
        qs.filter(
            metodo_pago_original=GestionCobro.METODO_EFECTIVO,
            estado_conversion=GestionCobro.CONV_SIN_CONVERTIR,
        ).aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )

    en_tramite_efectivo = (
        qs.filter(
            metodo_pago_original=GestionCobro.METODO_EFECTIVO,
            estado_conversion=GestionCobro.CONV_EN_TRAMITE,
        ).aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )

    # Todos los cobros depositados/con comprobante pendientes de validación
    en_tramite = (
        qs.filter(
            estado_conversion=GestionCobro.CONV_EN_TRAMITE,
        ).aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )

    # Efectivo recibido originalmente en campo que ya fue reclasificado y validado
    convertido = (
        qs.filter(
            metodo_pago_original=GestionCobro.METODO_EFECTIVO,
            estado_conversion=GestionCobro.CONV_CONVERTIDO,
        ).aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )

    # Total respaldado por comprobantes validados (efectivo convertido + depósitos directos)
    validados_totales = (
        qs.filter(
            estado_conversion=GestionCobro.CONV_CONVERTIDO,
        ).aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )
    depositos_directos_sin_tramite = (
        qs.exclude(metodo_pago_original=GestionCobro.METODO_EFECTIVO)
        .filter(estado_conversion=GestionCobro.CONV_SIN_CONVERTIR)
        .aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )

    # Efectivo bajo responsabilidad del cobrador hasta que la boleta sea validada
    efectivo_pendiente_total = efectivo_sin_convertir + en_tramite_efectivo
    total_depositos = validados_totales + depositos_directos_sin_tramite

    cierre, _ = CierreCajaCobrador.objects.update_or_create(
        cobrador=cobrador,
        fecha=fecha_obj,
        defaults={
            "sucursal": getattr(cobrador, "sucursal", None),
            "efectivo_pendiente_centavos": efectivo_pendiente_total,
            "en_tramite_deposito_centavos": en_tramite,
            "depositos_centavos": total_depositos,
            "convertido_centavos": convertido,
            "cantidad_cobros": qs.count(),
        },
    )
    return cierre


def sincronizar_con_notificaciones_cliente(
    boleta: DocumentoNotificacionCliente,
    usuario_actor=None,
    crear_alerta_admin: bool = True,
) -> tuple[ActividadDocumentoBoleta | None, NotificationCustomer | None]:
    """
    Vincula una boleta móvil (`apps.movil.DocumentoNotificacionCliente`) con el módulo
    oficial de Notificaciones al Cliente (`apps.actividades.models.DocumentoNotificacionCliente`
    y `NotificationCustomer`), y notifica a Administradores/Secretarias cuando está pendiente.
    """
    cobro = boleta.cobro
    estado_actividad = {
        DocumentoNotificacionCliente.VAL_PENDIENTE: None,
        DocumentoNotificacionCliente.VAL_VALIDADA: True,
        DocumentoNotificacionCliente.VAL_RECHAZADA: False,
    }.get(boleta.estado_validacion, None)

    etiqueta_origen = "Validación manual de oficina" if boleta.es_validacion_manual else "Cobranza móvil en campo"
    canal_lbl = boleta.get_canal_deposito_display() if boleta.canal_deposito else "Cuenta Bancaria"
    deposito_lbl = boleta.get_depositado_por_display() if boleta.depositado_por else "Cobrador"
    desc_partes = [
        f"{etiqueta_origen} · Cobro #{cobro.id} · Q {cobro.monto_quetzales}",
        f"Canal: {canal_lbl} · Depositado por: {deposito_lbl}",
    ]
    if boleta.observaciones:
        desc_partes.append(boleta.observaciones)
    if boleta.motivo_rechazo:
        desc_partes.append(f"Motivo rechazo: {boleta.motivo_rechazo}")
    descripcion = " | ".join(desc_partes)

    doc_act = boleta.documento_actividad
    creado_doc_act = False
    if doc_act is None:
        doc_act = ActividadDocumentoBoleta(
            cliente=cobro.cliente,
            cuota=cobro.cuota,
            numero_referencia=boleta.numero_referencia,
            description=descripcion,
            status=estado_actividad,
            sucursal=cobro.sucursal,
        )
        if boleta.imagen:
            doc_act.document = boleta.imagen.name
        doc_act._skip_movil_sync = True
        doc_act.save()
        creado_doc_act = True
    else:
        doc_act.numero_referencia = boleta.numero_referencia
        doc_act.description = descripcion
        doc_act.status = estado_actividad
        if boleta.imagen and (not doc_act.document or doc_act.document.name != boleta.imagen.name):
            doc_act.document = boleta.imagen.name
        doc_act._skip_movil_sync = True
        doc_act.save()

    notif_cli = boleta.notificacion_cliente
    if notif_cli is None:
        titulo_cli = (
            f"Comprobante de depósito registrado (Ref. {boleta.numero_referencia})"
            if not boleta.es_validacion_manual
            else f"Validación manual de comprobante (Ref. {boleta.numero_referencia})"
        )
        credito_cod = getattr(cobro.credito, "codigo_credito", None) or getattr(cobro.credito, "id", "")
        msg_cli = (
            f"Se asoció el comprobante de depósito Ref. {boleta.numero_referencia} "
            f"por Q {cobro.monto_quetzales} ({canal_lbl}) al crédito {credito_cod} "
            f"(Cuota #{getattr(cobro.cuota, 'mes', '-')}). Estado: {boleta.get_estado_validacion_display()}."
        )
        notif_cli = NotificationCustomer.objects.create(
            user=usuario_actor or cobro.cobrador,
            cliente=cobro.cliente,
            cuota=cobro.cuota,
            title=titulo_cli[:255],
            message=msg_cli,
        )
    else:
        # Actualizar mensaje con el estado más reciente
        notif_cli.message = (
            f"Comprobante Ref. {boleta.numero_referencia} por Q {cobro.monto_quetzales} "
            f"({canal_lbl}) · Estado actual: {boleta.get_estado_validacion_display()}."
        )
        notif_cli.save(update_fields=["message"])

    update_fields = []
    if boleta.documento_actividad_id != doc_act.id:
        boleta.documento_actividad = doc_act
        update_fields.append("documento_actividad")
    if boleta.notificacion_cliente_id != notif_cli.id:
        boleta.notificacion_cliente = notif_cli
        update_fields.append("notificacion_cliente")
    if update_fields:
        boleta.save(update_fields=update_fields)

    if crear_alerta_admin and creado_doc_act and boleta.estado_validacion == DocumentoNotificacionCliente.VAL_PENDIENTE:
        try:
            especificaciones = build_notificacion_especificaciones(
                view_name="actividades:detalle_boleta_cliente",
                kwargs={"id": doc_act.id},
            )
            credito_cod = getattr(cobro.credito, "codigo_credito", None) or getattr(cobro.credito, "id", "")
            mensaje = {
                "title": f"Boleta de campo registrada · {cobro.cliente.get_full_name()}",
                "message": (
                    f"{deposito_lbl} registró comprobante Ref. {boleta.numero_referencia} "
                    f"({canal_lbl}) por Q {cobro.monto_quetzales} para el crédito {credito_cod} "
                    f"(Cuota #{getattr(cobro.cuota, 'mes', '-')})."
                ),
                "especificaciones": especificaciones,
            }
            creacion_notificacion_administrador_secretaria(mensaje, cobro.sucursal)
        except Exception:
            pass

    return doc_act, notif_cli


def reclasificar_cobro_a_comprobante(
    cobro: GestionCobro,
    usuario_actor,
    numero_referencia: str,
    nuevo_metodo_pago: str = GestionCobro.METODO_BOLETA,
    canal_deposito: str = GestionCobro.CANAL_BANCO,
    depositado_por: str = GestionCobro.DEPOSITADO_COBRADOR,
    imagen=None,
    observaciones: str = "",
    es_validacion_manual: bool = False,
    validar_inmediatamente: bool = False,
    boleta_uuid=None,
    creado_local_at=None,
    request=None,
) -> tuple[GestionCobro, DocumentoNotificacionCliente, bool]:
    """
    Reclasifica un cobro (de efectivo en poder del cobrador a comprobante bancario/caja rural,
    o registra manualmente el comprobante si el cliente no lo reportó oportunamente):
      1. Actualiza el método de pago conservando `metodo_pago_original`.
      2. Crea/asocia `DocumentoNotificacionCliente` (móvil) con referencia e imagen opcional.
      3. Vincula con `apps.actividades` (Notificaciones al Cliente).
      4. Opcionalmente valida de inmediato (solo personal autorizado) creando `Payment`.
      5. Recalcula el `CierreCajaCobrador` del día del cobro.
    """
    ahora = timezone.now()
    ref_limpia = (numero_referencia or "").strip()
    obs_limpia = (observaciones or "").strip()
    metodo_destino = nuevo_metodo_pago or GestionCobro.METODO_BOLETA
    if metodo_destino == GestionCobro.METODO_EFECTIVO:
        metodo_destino = GestionCobro.METODO_BOLETA

    pago_creado = False

    with transaction.atomic():
        if not cobro.metodo_pago_original:
            cobro.metodo_pago_original = cobro.metodo_pago

        cobro.metodo_pago = metodo_destino
        cobro.canal_deposito = canal_deposito or GestionCobro.CANAL_BANCO
        cobro.depositado_por = depositado_por or GestionCobro.DEPOSITADO_COBRADOR
        cobro.reclasificado_en = ahora
        cobro.reclasificado_por = usuario_actor
        if cobro.estado_conversion != GestionCobro.CONV_CONVERTIDO:
            cobro.estado_conversion = GestionCobro.CONV_EN_TRAMITE
        cobro.save(
            update_fields=[
                "metodo_pago",
                "metodo_pago_original",
                "canal_deposito",
                "depositado_por",
                "reclasificado_en",
                "reclasificado_por",
                "estado_conversion",
                "actualizado_en",
            ]
        )

        boleta = None
        if boleta_uuid:
            boleta = DocumentoNotificacionCliente.objects.filter(uuid_origen_movil=boleta_uuid).first()

        if boleta is None:
            boleta = DocumentoNotificacionCliente.objects.create(
                uuid_origen_movil=boleta_uuid or uuid.uuid4(),
                cobro=cobro,
                numero_referencia=ref_limpia,
                canal_deposito=cobro.canal_deposito,
                depositado_por=cobro.depositado_por,
                es_validacion_manual=es_validacion_manual,
                observaciones=obs_limpia,
                estado_validacion=DocumentoNotificacionCliente.VAL_PENDIENTE,
                creado_local_at=creado_local_at or ahora,
            )
            if imagen is not None:
                boleta.imagen = imagen
                boleta.save(update_fields=["imagen", "actualizado_en"])
        else:
            boleta.numero_referencia = ref_limpia
            boleta.canal_deposito = cobro.canal_deposito
            boleta.depositado_por = cobro.depositado_por
            boleta.es_validacion_manual = es_validacion_manual
            if obs_limpia:
                boleta.observaciones = obs_limpia
            if imagen is not None:
                boleta.imagen = imagen
            boleta.save()

        sincronizar_con_notificaciones_cliente(
            boleta,
            usuario_actor=usuario_actor,
            crear_alerta_admin=not validar_inmediatamente,
        )

        fecha_local = timezone.localtime(cobro.creado_local_at).date()
        recalcular_cierre_caja(cobro.cobrador, fecha=fecha_local)

    if validar_inmediatamente:
        boleta, cobro, pago_creado = procesar_validacion_boleta(
            boleta=boleta,
            usuario_validador=usuario_actor,
            accion="VALIDAR",
            crear_pago=True,
            request=request,
        )
    else:
        try:
            log_user_action(
                user=usuario_actor,
                action="COBRO_MOVIL_RECLASIFICADO",
                details=(
                    f"Cobro #{cobro.id} reclasificado de {cobro.metodo_pago_original} a "
                    f"{cobro.metodo_pago} ({cobro.canal_deposito}) · Ref. {boleta.numero_referencia}."
                ),
                request=request,
                category_name="Pagos",
                metadata={
                    "cobro_id": cobro.id,
                    "boleta_id": boleta.id,
                    "documento_actividad_id": boleta.documento_actividad_id,
                    "es_validacion_manual": es_validacion_manual,
                },
            )
        except Exception:
            pass
        try:
            send_telegram_boleta_movil(boleta, evento="PENDIENTE")
        except Exception:
            pass

    return cobro, boleta, pago_creado


def procesar_validacion_boleta(
    boleta: DocumentoNotificacionCliente,
    usuario_validador,
    accion: str,
    motivo_rechazo: str = "",
    crear_pago: bool = True,
    request=None,
) -> tuple[DocumentoNotificacionCliente, GestionCobro, bool]:
    """
    Servicio central para validar o rechazar una boleta móvil (usado por API y Panel Web).
    - VALIDAR: marca boleta VALIDADA, convierte el cobro a CONVERTIDO, crea/vincula `Payment`
      con la imagen de la boleta y notifica a Telegram (TELAR - RECIBOS Y/O PAGOS).
    - RECHAZAR: marca boleta RECHAZADA con motivo, devuelve el cobro a SIN_CONVERTIR y
      notifica a Telegram (TELAR - COBRANZA).

    Retorna `(boleta, cobro, pago_creado)`.
    """
    accion_up = str(accion or "").upper()
    cobro = boleta.cobro
    ahora = timezone.now()
    pago_creado = False

    with transaction.atomic():
        if accion_up == "VALIDAR":
            boleta.estado_validacion = DocumentoNotificacionCliente.VAL_VALIDADA
            boleta.motivo_rechazo = ""
            boleta.validado_por = usuario_validador
            boleta.validado_at = ahora

            if crear_pago and boleta.pago_vinculado_id is None and cobro.credito_id:
                pago_existente = Payment.objects.filter(
                    numero_referencia=boleta.numero_referencia
                ).first()
                if pago_existente is not None:
                    boleta.pago_vinculado = pago_existente
                else:
                    pago = Payment(
                        credit=cobro.credito,
                        cliente=cobro.cliente,
                        monto=cobro.monto_quetzales,
                        numero_referencia=boleta.numero_referencia,
                        fecha_emision=cobro.creado_local_at,
                        estado_transaccion="PENDIENTE",
                        descripcion=(
                            f"Boleta móvil validada · Cobro #{cobro.id} · "
                            f"Cobrador: {cobro.cobrador.get_full_name()}"
                        ),
                        tipo_pago="CREDITO",
                        sucursal=cobro.sucursal,
                    )
                    if boleta.imagen:
                        pago.boleta = boleta.imagen.name
                    pago.save()
                    boleta.pago_vinculado = pago
                    pago_creado = True

            boleta.save()
            if cobro.metodo_pago == GestionCobro.METODO_EFECTIVO:
                cobro.metodo_pago = GestionCobro.METODO_BOLETA
            if not cobro.reclasificado_en and cobro.metodo_pago_original == GestionCobro.METODO_EFECTIVO:
                cobro.reclasificado_en = ahora
                cobro.reclasificado_por = usuario_validador
            cobro.estado_conversion = GestionCobro.CONV_CONVERTIDO
            cobro.save(
                update_fields=[
                    "metodo_pago",
                    "reclasificado_en",
                    "reclasificado_por",
                    "estado_conversion",
                    "actualizado_en",
                ]
            )
            sincronizar_con_notificaciones_cliente(
                boleta,
                usuario_actor=usuario_validador,
                crear_alerta_admin=False,
            )
        else:
            boleta.estado_validacion = DocumentoNotificacionCliente.VAL_RECHAZADA
            boleta.motivo_rechazo = (motivo_rechazo or "").strip()
            boleta.validado_por = usuario_validador
            boleta.validado_at = ahora
            boleta.save()

            # Si fue reclasificado desde efectivo y se rechaza la boleta,
            # vuelve a figurar como efectivo pendiente en poder del cobrador.
            cobro.metodo_pago = cobro.metodo_pago_original or GestionCobro.METODO_EFECTIVO
            cobro.estado_conversion = GestionCobro.CONV_SIN_CONVERTIR
            cobro.save(update_fields=["metodo_pago", "estado_conversion", "actualizado_en"])
            sincronizar_con_notificaciones_cliente(
                boleta,
                usuario_actor=usuario_validador,
                crear_alerta_admin=False,
            )

        recalcular_cierre_caja(
            cobro.cobrador,
            fecha=timezone.localtime(cobro.creado_local_at).date(),
        )

    try:
        log_user_action(
            user=usuario_validador,
            action=f"BOLETA_MOVIL_{accion_up}",
            details=(
                f"Boleta #{boleta.id} (Ref {boleta.numero_referencia}) marcada como "
                f"{boleta.estado_validacion}."
            ),
            request=request,
            category_name="Pagos",
            metadata={
                "boleta_id": boleta.id,
                "cobro_id": cobro.id,
                "pago_vinculado_id": boleta.pago_vinculado_id,
                "pago_creado": pago_creado,
                "motivo": boleta.motivo_rechazo,
            },
        )
    except Exception:
        pass

    try:
        send_telegram_boleta_movil(boleta, evento=boleta.estado_validacion)
    except Exception:
        pass

    return boleta, cobro, pago_creado
