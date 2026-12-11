import uuid
from datetime import date, datetime, time

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.response import Response

from apps.actividades.utils import log_user_action
from apps.financings.models import Payment
from apps.users.models import PermisoUsuario
from project.telegram_bot import send_telegram_boleta_movil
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
            metodo_pago=GestionCobro.METODO_EFECTIVO,
            estado_conversion=GestionCobro.CONV_SIN_CONVERTIR,
        ).aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )

    en_tramite = (
        qs.filter(
            metodo_pago=GestionCobro.METODO_EFECTIVO,
            estado_conversion=GestionCobro.CONV_EN_TRAMITE,
        ).aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )

    convertido = (
        qs.filter(
            estado_conversion=GestionCobro.CONV_CONVERTIDO,
        ).aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )

    # Depósitos directos (boleta/transferencia) + efectivo ya convertido o en trámite
    depositos_directos = (
        qs.exclude(metodo_pago=GestionCobro.METODO_EFECTIVO)
        .aggregate(total=Sum("monto_centavos"))["total"]
        or 0
    )

    # En la app (Cap. 7): efectivoPendiente = cobros en efectivo con estadoConversion != CONVERTIDO
    efectivo_pendiente_total = efectivo_sin_convertir + en_tramite
    total_depositos = depositos_directos + convertido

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
            cobro.estado_conversion = GestionCobro.CONV_CONVERTIDO
            cobro.save(update_fields=["estado_conversion", "actualizado_en"])
        else:
            boleta.estado_validacion = DocumentoNotificacionCliente.VAL_RECHAZADA
            boleta.motivo_rechazo = (motivo_rechazo or "").strip()
            boleta.validado_por = usuario_validador
            boleta.validado_at = ahora
            boleta.save()

            cobro.estado_conversion = GestionCobro.CONV_SIN_CONVERTIR
            cobro.save(update_fields=["estado_conversion", "actualizado_en"])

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
