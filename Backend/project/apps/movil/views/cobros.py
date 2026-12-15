from datetime import date, datetime, timedelta
from decimal import Decimal
import uuid

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.actividades.utils import log_user_action
from apps.customers.models import Cobranza, CreditCounselor
from apps.financings.models import Credit, PaymentPlan
from project.telegram_bot import send_telegram_boleta_movil

from apps.movil.models import (
    DocumentoNotificacionCliente,
    GestionCobro,
)
from apps.movil.permissions import (
    DispositivoActivoPermission,
    EsSupervisorMovilPermission,
    ROLES_SUPERVISOR_MOVIL,
)
from apps.movil.serializers import (
    CATALOGOS_COBRANZA_MOVIL,
    CierreCajaSerializer,
    DocumentoNotificacionCreateSerializer,
    DocumentoNotificacionSerializer,
    GestionCobroCreateSerializer,
    GestionCobroSerializer,
    ReclasificarCobroSerializer,
    ValidarBoletaSerializer,
)
from apps.movil.services import (
    buscar_respuesta_idempotente,
    guardar_respuesta_idempotente,
    procesar_validacion_boleta,
    recalcular_cierre_caja,
    reclasificar_cobro_a_comprobante,
    sincronizar_con_notificaciones_cliente,
)
from apps.movil.views.ubicacion import registrar_puntos_ubicacion

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB


def _decimal_a_centavos(valor) -> int:
    try:
        return int((Decimal(str(valor or 0)) * Decimal("100")).quantize(Decimal("1")))
    except Exception:
        return 0


def _parse_iso_datetime(raw: str | None):
    if not raw:
        return None
    dt = parse_datetime(raw)
    if dt is not None and timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def _serializar_cuota_cartera(cuota, es_vigente: bool = False) -> dict:
    return {
        "id": cuota.id,
        "credito_id": cuota.credit_id_id,
        "mes": cuota.mes,
        "fecha_inicio": cuota.start_date.isoformat() if cuota.start_date else None,
        "fecha_vencimiento": cuota.due_date.isoformat() if cuota.due_date else None,
        "fecha_limite": cuota.fecha_limite.isoformat() if cuota.fecha_limite else None,
        "cuota_centavos": _decimal_a_centavos(cuota.installment),
        "capital_centavos": _decimal_a_centavos(cuota.principal),
        "interes_centavos": _decimal_a_centavos(cuota.interest),
        "mora_centavos": _decimal_a_centavos(cuota.mora),
        "saldo_pendiente_centavos": _decimal_a_centavos(cuota.saldo_pendiente),
        "cuota_vencida": cuota.cuota_vencida,
        "pagada": cuota.status,
        "es_cuota_vigente": es_vigente,
    }


def _a_fecha_local(valor) -> date | None:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        if timezone.is_aware(valor):
            return timezone.localtime(valor).date()
        return valor.date()
    if isinstance(valor, date):
        return valor
    return None


def determinar_cuota_vigente_de_lista(cuotas_credito: list, hoy: date):
    """
    Determina la cuota vigente de un crédito replicando la regla oficial de
    `scripts/pagos/cuota_pagar.py` (`obtener_cuota_vigente`):
      1. Cuota impaga dentro del rango [start_date <= hoy < fecha_limite] (o <= due_date si no hay fecha_limite).
      2. Si no hay impaga en rango, cuota más antigua pendiente de pago (status=False).
      3. Fallback: última cuota registrada del crédito.
    """
    if not cuotas_credito:
        return None

    impagas = [c for c in cuotas_credito if not c.status]

    for c in impagas:
        inicio = _a_fecha_local(c.start_date)
        limite = _a_fecha_local(c.fecha_limite)
        vence = _a_fecha_local(c.due_date)

        if inicio and limite and inicio <= hoy < limite:
            return c
        if inicio and not limite and vence and inicio <= hoy <= vence:
            return c

    if impagas:
        return impagas[0]

    return cuotas_credito[-1]


class CarteraMovilAPIView(APIView):
    """
    GET /api/movil/cartera/
    Descarga los clientes, créditos vigentes y cuotas pendientes asignados al cobrador/sucursal
    para poblar la base de datos cifrada local (Drift) y operar 100% sin conexión.

    Soporta:
      - `?q=<texto>`: búsqueda por cliente (nombre, apellido, código, DPI) y/o código de crédito.
      - `?cliente_id=<id>`: filtrar créditos de un cliente específico.
      - `?updated_after=<ISO>`: sincronización incremental.

    Cada crédito incluye `cuota_vigente_id` y `cuota_vigente`, y cada cuota incluye
    `fecha_inicio` y `es_cuota_vigente` para autoseleccionar la cuota vigente tanto online como offline.
    """

    permission_classes = [DispositivoActivoPermission]

    def get(self, request):
        user = request.user
        role_name = getattr(getattr(user, "rol", None), "role_name", "") or ""

        creditos_qs = Credit.objects.filter(is_paid_off=False, estado_judicial=False).select_related(
            "customer_id", "sucursal", "asesor_de_credito"
        )

        if role_name in ("Asesor de Crédito", "Cobrador"):
            asesor = CreditCounselor.objects.filter(usuario=user).first()
            if asesor is not None:
                creditos_qs = creditos_qs.filter(asesor_de_credito=asesor)
            elif user.sucursal_id:
                creditos_qs = creditos_qs.filter(sucursal_id=user.sucursal_id)
        elif user.sucursal_id and role_name not in ("Administrador", "Programador"):
            creditos_qs = creditos_qs.filter(sucursal_id=user.sucursal_id)

        cliente_id_param = request.query_params.get("cliente_id")
        if cliente_id_param:
            try:
                creditos_qs = creditos_qs.filter(customer_id_id=int(cliente_id_param))
            except ValueError:
                pass

        q = (request.query_params.get("q") or "").strip()
        if q:
            filtro_q = Q()
            for token in q.split():
                filtro_q &= (
                    Q(codigo_credito__icontains=token)
                    | Q(customer_id__first_name__icontains=token)
                    | Q(customer_id__last_name__icontains=token)
                    | Q(customer_id__customer_code__icontains=token)
                    | Q(customer_id__identification_number__icontains=token)
                    | Q(customer_id__telephone__icontains=token)
                )
            creditos_qs = creditos_qs.filter(filtro_q)

        updated_after = _parse_iso_datetime(request.query_params.get("updated_after"))
        if updated_after is not None:
            creditos_qs = creditos_qs.filter(fecha_actualizacion__gte=updated_after.date())

        creditos = list(creditos_qs.order_by("customer_id__first_name", "id"))
        credit_ids = [c.id for c in creditos]

        cuotas_qs = (
            PaymentPlan.objects.filter(credit_id_id__in=credit_ids, status=False)
            .order_by("credit_id_id", "mes", "due_date", "id")
        )

        cuotas_por_credito: dict[int, list] = {}
        for cuota in cuotas_qs:
            cuotas_por_credito.setdefault(cuota.credit_id_id, []).append(cuota)

        ahora = timezone.localtime(timezone.now())
        hoy = ahora.date()

        cobranzas_qs = (
            Cobranza.objects.filter(
                credito_id__in=credit_ids,
                estado_cobranza__iexact="PENDIENTE",
                fecha_registro__year=hoy.year,
                fecha_registro__month=hoy.month,
            )
            .order_by("credito_id", "-fecha_gestion", "-id")
        )
        cobranza_activa_por_credito: dict[int, Cobranza] = {}
        for cob in cobranzas_qs:
            if cob.credito_id not in cobranza_activa_por_credito:
                cobranza_activa_por_credito[cob.credito_id] = cob

        clientes_map = {}
        creditos_data = []
        cuotas_data = []

        for cred in creditos:
            cli = cred.customer_id
            cliente_nombre = cli.get_full_name() if cli else ""
            if cli:
                if cli.id not in clientes_map:
                    clientes_map[cli.id] = {
                        "id": cli.id,
                        "codigo_cliente": cli.customer_code,
                        "nombre": cliente_nombre,
                        "telefono": cli.telephone or "",
                        "nit": cli.number_nit or "CF",
                        "identificacion": cli.identification_number or "",
                        "cantidad_creditos": 0,
                        "creditos_ids": [],
                    }
                clientes_map[cli.id]["cantidad_creditos"] += 1
                clientes_map[cli.id]["creditos_ids"].append(cred.id)

            lista_cuotas = cuotas_por_credito.get(cred.id, [])
            cuota_vigente = determinar_cuota_vigente_de_lista(lista_cuotas, hoy)
            cuota_vigente_id = cuota_vigente.id if cuota_vigente is not None else None

            for c in lista_cuotas:
                cuotas_data.append(_serializar_cuota_cartera(c, es_vigente=(c.id == cuota_vigente_id)))

            creditos_data.append(
                {
                    "id": cred.id,
                    "codigo_credito": cred.codigo_credito or f"CRED-{cred.id}",
                    "cliente_id": cred.customer_id_id,
                    "cliente_nombre": cliente_nombre,
                    "cliente_codigo": cli.customer_code if cli else "",
                    "cliente_identificacion": (cli.identification_number or "") if cli else "",
                    "sucursal_id": cred.sucursal_id,
                    "monto_centavos": _decimal_a_centavos(cred.monto),
                    "saldo_actual_centavos": _decimal_a_centavos(cred.saldo_actual),
                    "saldo_pendiente_centavos": _decimal_a_centavos(cred.saldo_pendiente),
                    "plazo": cred.plazo,
                    "forma_de_pago": cred.forma_de_pago,
                    "estado_judicial": cred.estado_judicial,
                    "cuota_vigente_id": cuota_vigente_id,
                    "cuota_vigente": (
                        _serializar_cuota_cartera(cuota_vigente, es_vigente=True)
                        if cuota_vigente is not None
                        else None
                    ),
                    "cobranza_activa": (
                        {
                            "id": cob_act.id,
                            "codigo_gestion": cob_act.codigo_gestion,
                            "cuota_id": cob_act.cuota_id,
                            "tipo_cobranza": cob_act.tipo_cobranza,
                            "tipo_gestion": cob_act.tipo_gestion,
                            "resultado": cob_act.resultado,
                            "estado_cobranza": cob_act.estado_cobranza,
                            "fecha_gestion": cob_act.fecha_gestion.isoformat() if cob_act.fecha_gestion else None,
                            "fecha_promesa_pago": (
                                cob_act.fecha_promesa_pago.isoformat() if cob_act.fecha_promesa_pago else None
                            ),
                            "fecha_seguimiento": (
                                cob_act.fecha_seguimiento.isoformat() if cob_act.fecha_seguimiento else None
                            ),
                            "observaciones": cob_act.observaciones or "",
                            "count": cob_act.count,
                        }
                        if (cob_act := cobranza_activa_por_credito.get(cred.id)) is not None
                        else None
                    ),
                }
            )

        return Response(
            {
                "server_time": ahora.isoformat(),
                "clientes": list(clientes_map.values()),
                "creditos": creditos_data,
                "catalogos_cobranza": CATALOGOS_COBRANZA_MOVIL,
            },
            status=status.HTTP_200_OK,
        )


class GestionCobroListCreateAPIView(APIView):
    """
    GET /api/cobros/   -> Lista los cobros del cobrador autenticado.
    POST /api/cobros/  -> Crea un cobro de forma idempotente (`uuid_origen_movil` + `Idempotency-Key`).
                          Acepta JSON o multipart/form-data y permite adjuntar opcionalmente
                          un comprobante (`numero_referencia`, `canal_deposito`, `depositado_por`, `imagen`).
    """

    permission_classes = [DispositivoActivoPermission]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    throttle_scope = "movil_sync"

    def get(self, request):
        qs = GestionCobro.objects.filter(cobrador=request.user).select_related(
            "cliente", "credito", "cuota"
        ).prefetch_related("documentos")

        fecha_str = request.query_params.get("fecha")
        if fecha_str:
            fecha_obj = parse_date(fecha_str)
            if fecha_obj:
                qs = qs.filter(creado_local_at__date=fecha_obj)

        since = _parse_iso_datetime(request.query_params.get("since"))
        if since:
            qs = qs.filter(actualizado_en__gte=since)

        return Response(GestionCobroSerializer(qs, many=True).data, status=status.HTTP_200_OK)

    def post(self, request):
        cached = buscar_respuesta_idempotente(request)
        if cached is not None:
            return cached

        serializer = GestionCobroCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        uuid_movil = v["uuid_origen_movil"]
        existente = (
            GestionCobro.objects.filter(uuid_origen_movil=uuid_movil)
            .select_related("cliente", "credito", "cuota")
            .prefetch_related("documentos")
            .first()
        )
        if existente is not None:
            if existente.cobrador_id != request.user.id:
                return Response(
                    {
                        "code": "conflicto_uuid",
                        "detail": "El uuid_origen_movil ya pertenece a otro cobrador.",
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            data = GestionCobroSerializer(existente).data
            data["already_exists"] = True
            guardar_respuesta_idempotente(request, status.HTTP_200_OK, data)
            return Response(data, status=status.HTTP_200_OK)

        disp = getattr(request, "dispositivo_movil", None)
        device_uuid = disp.device_id if disp else None
        if device_uuid is None:
            raw_dev = (request.headers.get("X-Device-Id") or "").strip()
            try:
                device_uuid = uuid.UUID(raw_dev) if raw_dev else None
            except ValueError:
                device_uuid = None

        creado_local = v.get("creado_local_at") or timezone.now()
        if timezone.is_naive(creado_local):
            creado_local = timezone.make_aware(creado_local, timezone.get_current_timezone())

        archivo = (
            request.FILES.get("imagen")
            or request.FILES.get("file")
            or request.FILES.get("foto")
            or request.FILES.get("image")
            or request.FILES.get("boleta")
            or request.FILES.get("comprobante")
            or next(iter(request.FILES.values()), None)
        )
        if archivo is not None and archivo.size > MAX_IMAGE_BYTES:
            return Response(
                {"code": "imagen_muy_grande", "detail": "La imagen excede el tamaño máximo permitido de 10 MB."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        num_ref = (v.get("numero_referencia") or "").strip()
        if archivo is not None and not num_ref:
            return Response(
                {
                    "code": "referencia_requerida",
                    "detail": "Debe ingresar numero_referencia al adjuntar la imagen de un comprobante.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            metodo_inicial = v["metodo_pago"]
            metodo_original = v["metodo_pago_original"]
            estado_inicial = GestionCobro.CONV_SIN_CONVERTIR
            canal_dep = v.get("canal_deposito") or ""
            dep_por = v.get("depositado_por") or ""
            reclasif_en = None
            reclasif_por = None

            if num_ref:
                estado_inicial = GestionCobro.CONV_EN_TRAMITE
                if not canal_dep:
                    canal_dep = (
                        GestionCobro.CANAL_TRANSFERENCIA
                        if metodo_inicial == GestionCobro.METODO_TRANSFERENCIA
                        else GestionCobro.CANAL_BANCO
                    )
                if not dep_por:
                    dep_por = GestionCobro.DEPOSITADO_COBRADOR
                if metodo_inicial == GestionCobro.METODO_EFECTIVO:
                    metodo_inicial = GestionCobro.METODO_BOLETA
                    reclasif_en = timezone.now()
                    reclasif_por = request.user

            cobro = GestionCobro.objects.create(
                uuid_origen_movil=uuid_movil,
                cobrador=request.user,
                device_id=device_uuid,
                sucursal=getattr(v["credito_obj"], "sucursal", None) or getattr(request.user, "sucursal", None),
                cliente=v["cliente_obj"],
                credito=v["credito_obj"],
                cuota=v["cuota_obj"],
                monto_centavos=v["monto_centavos"],
                metodo_pago=metodo_inicial,
                metodo_pago_original=metodo_original,
                estado_conversion=estado_inicial,
                canal_deposito=canal_dep,
                depositado_por=dep_por,
                reclasificado_en=reclasif_en,
                reclasificado_por=reclasif_por,
                observaciones=v.get("observaciones", ""),
                latitud=v.get("latitud"),
                longitud=v.get("longitud"),
                creado_local_at=creado_local,
            )

            boleta_creada = None
            if num_ref:
                boleta_creada = DocumentoNotificacionCliente.objects.create(
                    uuid_origen_movil=v.get("boleta_uuid") or uuid.uuid4(),
                    cobro=cobro,
                    numero_referencia=num_ref,
                    canal_deposito=canal_dep,
                    depositado_por=dep_por,
                    observaciones=(v.get("observaciones_comprobante") or "").strip(),
                    estado_validacion=DocumentoNotificacionCliente.VAL_PENDIENTE,
                    creado_local_at=creado_local,
                )
                if archivo is not None:
                    boleta_creada.imagen = archivo
                    boleta_creada.save(update_fields=["imagen", "actualizado_en"])
                sincronizar_con_notificaciones_cliente(
                    boleta_creada,
                    usuario_actor=request.user,
                    crear_alerta_admin=True,
                )

            if v.get("latitud") is not None and v.get("longitud") is not None:
                registrar_puntos_ubicacion(
                    user=request.user,
                    dispositivo=disp,
                    puntos=[
                        {
                            "latitud": v["latitud"],
                            "longitud": v["longitud"],
                            "evento": "COBRO",
                            "capturado_en": creado_local,
                        }
                    ],
                    device_uuid=device_uuid,
                )
            fecha_local = timezone.localtime(cobro.creado_local_at).date()
            recalcular_cierre_caja(request.user, fecha=fecha_local)

            data = GestionCobroSerializer(cobro).data
            data["already_exists"] = False
            guardar_respuesta_idempotente(request, status.HTTP_201_CREATED, data)

        if boleta_creada is not None:
            try:
                send_telegram_boleta_movil(boleta_creada, evento="PENDIENTE")
            except Exception:
                pass

        return Response(data, status=status.HTTP_201_CREATED)


class GestionCobroDetailDeleteAPIView(APIView):
    """
    GET    /api/cobros/<uuid_local>/  -> Detalle de un cobro móvil.
    DELETE /api/cobros/<uuid_local>/  -> Elimina un cobro no validado/convertido, limpia
                                         boletas pendientes vinculadas y recalcula el cierre de caja.
    """

    permission_classes = [DispositivoActivoPermission]
    throttle_scope = "movil_sync"

    def _get_cobro(self, request, uuid_local):
        role_name = getattr(getattr(request.user, "rol", None), "role_name", "") or ""
        es_supervisor = getattr(request.user, "is_superuser", False) or role_name in ROLES_SUPERVISOR_MOVIL
        qs = GestionCobro.objects.select_related(
            "cobrador", "cliente", "credito", "cuota", "sucursal"
        ).prefetch_related("documentos", "documentos__documento_actividad")
        if es_supervisor:
            return get_object_or_404(qs, uuid_origen_movil=uuid_local)
        return get_object_or_404(qs, uuid_origen_movil=uuid_local, cobrador=request.user)

    def get(self, request, uuid_local):
        cobro = self._get_cobro(request, uuid_local)
        return Response(GestionCobroSerializer(cobro).data, status=status.HTTP_200_OK)

    def delete(self, request, uuid_local):
        cached = buscar_respuesta_idempotente(request)
        if cached is not None:
            return cached

        cobro = self._get_cobro(request, uuid_local)
        tiene_validada = cobro.documentos.filter(
            Q(estado_validacion=DocumentoNotificacionCliente.VAL_VALIDADA)
            | Q(pago_vinculado__isnull=False)
        ).exists()

        if cobro.estado_conversion == GestionCobro.CONV_CONVERTIDO or tiene_validada:
            return Response(
                {
                    "code": "cobro_ya_convertido",
                    "detail": "No se puede eliminar un cobro que ya fue validado o convertido a pago.",
                },
                status=status.HTTP_409_CONFLICT,
            )

        cobrador = cobro.cobrador
        fecha_local = timezone.localtime(cobro.creado_local_at).date()
        info_log = {
            "cobro_id": cobro.id,
            "uuid_origen_movil": str(cobro.uuid_origen_movil),
            "cliente_id": cobro.cliente_id,
            "credito_id": cobro.credito_id,
            "cuota_id": cobro.cuota_id,
            "monto_centavos": cobro.monto_centavos,
            "metodo_pago": cobro.metodo_pago,
            "estado_conversion": cobro.estado_conversion,
        }

        with transaction.atomic():
            # Limpiar documentos pendientes en el módulo de notificaciones al cliente si aún no están aprobados
            for doc in list(cobro.documentos.select_related("documento_actividad").all()):
                doc_act = doc.documento_actividad
                if doc_act is not None and doc_act.status is not True:
                    doc_act.delete()

            cobro.delete()
            cierre = recalcular_cierre_caja(cobrador, fecha=fecha_local)
            payload = {
                "eliminado": True,
                "uuid_origen_movil": info_log["uuid_origen_movil"],
                "cierre_caja": CierreCajaSerializer(cierre).data,
                "detail": "Cobro eliminado correctamente y cierre de caja actualizado.",
            }
            guardar_respuesta_idempotente(request, status.HTTP_200_OK, payload)

        try:
            log_user_action(
                user=request.user,
                action="COBRO_MOVIL_ELIMINADO",
                details=(
                    f"Se eliminó el cobro móvil #{info_log['cobro_id']} "
                    f"(UUID {info_log['uuid_origen_movil']})."
                ),
                request=request,
                category_name="Pagos",
                metadata=info_log,
            )
        except Exception:
            pass

        return Response(payload, status=status.HTTP_200_OK)


class MarcarDepositoAPIView(APIView):
    """
    POST /api/cobros/<uuid_local>/marcar-deposito/
    Cambia `estado_conversion` del cobro a `EN_TRAMITE_DEPOSITO` (acción "Voy a depositar").
    """

    permission_classes = [DispositivoActivoPermission]
    throttle_scope = "movil_sync"

    def post(self, request, uuid_local):
        cached = buscar_respuesta_idempotente(request)
        if cached is not None:
            return cached

        cobro = get_object_or_404(
            GestionCobro.objects.select_related("cliente", "credito", "cuota").prefetch_related("documentos"),
            uuid_origen_movil=uuid_local,
            cobrador=request.user,
        )

        # Política "el servidor gana": nunca degradar un cobro ya convertido
        if cobro.estado_conversion == GestionCobro.CONV_CONVERTIDO:
            payload = {
                "code": "cobro_ya_convertido",
                "detail": "Este cobro ya fue convertido y validado en el servidor.",
                "cobro": GestionCobroSerializer(cobro).data,
            }
            return Response(payload, status=status.HTTP_409_CONFLICT)

        with transaction.atomic():
            if cobro.estado_conversion != GestionCobro.CONV_EN_TRAMITE:
                cobro.estado_conversion = GestionCobro.CONV_EN_TRAMITE
                cobro.save(update_fields=["estado_conversion", "actualizado_en"])
            fecha_local = timezone.localtime(cobro.creado_local_at).date()
            recalcular_cierre_caja(request.user, fecha=fecha_local)

            data = GestionCobroSerializer(cobro).data
            guardar_respuesta_idempotente(request, status.HTTP_200_OK, data)

        return Response(data, status=status.HTTP_200_OK)


class ReclasificarCobroAPIView(APIView):
    """
    POST /api/cobros/<uuid_local>/reclasificar/
    Reclasifica un cobro de campo (p. ej. registrado en EFECTIVO) a un pago respaldado por
    comprobante bancario o de caja rural, asocia la boleta (con imagen opcional) y la vincula
    con el módulo de notificaciones al cliente, manteniendo sincronizado el cierre de caja.
    """

    permission_classes = [DispositivoActivoPermission]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    throttle_scope = "movil_sync"

    def post(self, request, uuid_local):
        cached = buscar_respuesta_idempotente(request)
        if cached is not None:
            return cached

        role_name = getattr(getattr(request.user, "rol", None), "role_name", "") or ""
        es_supervisor = getattr(request.user, "is_superuser", False) or role_name in ROLES_SUPERVISOR_MOVIL

        qs = GestionCobro.objects.select_related(
            "cobrador", "cliente", "credito", "cuota", "sucursal"
        ).prefetch_related("documentos")
        if es_supervisor:
            cobro = get_object_or_404(qs, uuid_origen_movil=uuid_local)
        else:
            cobro = get_object_or_404(qs, uuid_origen_movil=uuid_local, cobrador=request.user)

        if cobro.estado_conversion == GestionCobro.CONV_CONVERTIDO:
            return Response(
                {
                    "code": "cobro_ya_convertido",
                    "detail": "Este cobro ya fue convertido y validado en el servidor.",
                    "cobro": GestionCobroSerializer(cobro).data,
                },
                status=status.HTTP_409_CONFLICT,
            )

        serializer = ReclasificarCobroSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        archivo = (
            request.FILES.get("imagen")
            or request.FILES.get("file")
            or request.FILES.get("foto")
            or request.FILES.get("image")
            or request.FILES.get("boleta")
            or request.FILES.get("comprobante")
            or next(iter(request.FILES.values()), None)
        )
        if archivo is not None and archivo.size > MAX_IMAGE_BYTES:
            return Response(
                {"code": "imagen_muy_grande", "detail": "La imagen excede el tamaño máximo permitido de 10 MB."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        validar_ya = bool(v.get("validar_inmediatamente", False)) and es_supervisor

        cobro, boleta, pago_creado = reclasificar_cobro_a_comprobante(
            cobro=cobro,
            usuario_actor=request.user,
            numero_referencia=v["numero_referencia"],
            nuevo_metodo_pago=v.get("metodo_pago", GestionCobro.METODO_BOLETA),
            canal_deposito=v.get("canal_deposito", GestionCobro.CANAL_BANCO),
            depositado_por=v.get("depositado_por", GestionCobro.DEPOSITADO_COBRADOR),
            imagen=archivo,
            observaciones=v.get("observaciones", ""),
            es_validacion_manual=False,
            validar_inmediatamente=validar_ya,
            boleta_uuid=v.get("boleta_uuid"),
            creado_local_at=v.get("creado_local_at"),
            request=request,
        )

        cierre = recalcular_cierre_caja(
            cobro.cobrador,
            fecha=timezone.localtime(cobro.creado_local_at).date(),
        )
        data = {
            "pago_creado": pago_creado,
            "cobro": GestionCobroSerializer(cobro).data,
            "boleta": DocumentoNotificacionSerializer(boleta).data,
            "cierre_caja": CierreCajaSerializer(cierre).data,
        }
        guardar_respuesta_idempotente(request, status.HTTP_200_OK, data)
        return Response(data, status=status.HTTP_200_OK)


class ValidacionManualCobroAPIView(APIView):
    """
    POST /api/cobros/<uuid_local>/validacion-manual/
    Endpoint exclusivo para personal autorizado (Administrador / Programador / Secretari@).
    Permite registrar y validar manualmente el comprobante de depósito cuando el cliente no lo
    reportó oportunamente, reclasificando el cobro, vinculándolo al módulo de notificaciones al
    cliente y sincronizando el cierre de caja del cobrador.
    """

    permission_classes = [EsSupervisorMovilPermission]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def post(self, request, uuid_local):
        cobro = get_object_or_404(
            GestionCobro.objects.select_related(
                "cobrador", "cliente", "credito", "cuota", "sucursal"
            ).prefetch_related("documentos"),
            uuid_origen_movil=uuid_local,
        )

        if cobro.estado_conversion == GestionCobro.CONV_CONVERTIDO:
            return Response(
                {
                    "code": "cobro_ya_convertido",
                    "detail": "Este cobro ya fue convertido y validado.",
                    "cobro": GestionCobroSerializer(cobro).data,
                },
                status=status.HTTP_409_CONFLICT,
            )

        datos = request.data.copy()
        if "validar_inmediatamente" not in datos:
            datos["validar_inmediatamente"] = True

        serializer = ReclasificarCobroSerializer(data=datos)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        archivo = (
            request.FILES.get("imagen")
            or request.FILES.get("file")
            or request.FILES.get("foto")
            or request.FILES.get("image")
            or request.FILES.get("boleta")
            or request.FILES.get("comprobante")
            or next(iter(request.FILES.values()), None)
        )
        if archivo is not None and archivo.size > MAX_IMAGE_BYTES:
            return Response(
                {"code": "imagen_muy_grande", "detail": "La imagen excede el tamaño máximo permitido de 10 MB."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cobro, boleta, pago_creado = reclasificar_cobro_a_comprobante(
            cobro=cobro,
            usuario_actor=request.user,
            numero_referencia=v["numero_referencia"],
            nuevo_metodo_pago=v.get("metodo_pago", GestionCobro.METODO_BOLETA),
            canal_deposito=v.get("canal_deposito", GestionCobro.CANAL_BANCO),
            depositado_por=v.get("depositado_por", GestionCobro.DEPOSITADO_CLIENTE),
            imagen=archivo,
            observaciones=v.get("observaciones", ""),
            es_validacion_manual=True,
            validar_inmediatamente=bool(v.get("validar_inmediatamente", True)),
            boleta_uuid=v.get("boleta_uuid"),
            creado_local_at=v.get("creado_local_at"),
            request=request,
        )

        cierre = recalcular_cierre_caja(
            cobro.cobrador,
            fecha=timezone.localtime(cobro.creado_local_at).date(),
        )
        return Response(
            {
                "pago_creado": pago_creado,
                "cobro": GestionCobroSerializer(cobro).data,
                "boleta": DocumentoNotificacionSerializer(boleta).data,
                "cierre_caja": CierreCajaSerializer(cierre).data,
            },
            status=status.HTTP_200_OK,
        )


class DocumentoBoletaListCreateAPIView(APIView):
    """
    GET /api/boletas/   -> Lista boletas del cobrador autenticado.
    POST /api/boletas/  -> Crea metadatos de boleta (`DocumentoNotificacionCliente`) de forma idempotente.
    """

    permission_classes = [DispositivoActivoPermission]
    throttle_scope = "movil_sync"

    def get(self, request):
        qs = DocumentoNotificacionCliente.objects.filter(
            cobro__cobrador=request.user
        ).select_related("cobro", "cobro__cliente")

        since = _parse_iso_datetime(request.query_params.get("since"))
        if since:
            qs = qs.filter(actualizado_en__gte=since)

        return Response(DocumentoNotificacionSerializer(qs, many=True).data, status=status.HTTP_200_OK)

    def post(self, request):
        cached = buscar_respuesta_idempotente(request)
        if cached is not None:
            return cached

        serializer = DocumentoNotificacionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        uuid_movil = v["uuid_origen_movil"]
        existente = (
            DocumentoNotificacionCliente.objects.filter(uuid_origen_movil=uuid_movil)
            .select_related("cobro", "cobro__cliente")
            .first()
        )
        if existente is not None:
            if existente.cobro.cobrador_id != request.user.id:
                return Response(
                    {"code": "conflicto_uuid", "detail": "El uuid_origen_movil pertenece a otro cobrador."},
                    status=status.HTTP_409_CONFLICT,
                )
            data = DocumentoNotificacionSerializer(existente).data
            data["already_exists"] = True
            guardar_respuesta_idempotente(request, status.HTTP_200_OK, data)
            return Response(data, status=status.HTTP_200_OK)

        cobro = v["cobro_obj"]
        if cobro.cobrador_id != request.user.id:
            return Response(
                {"code": "sin_permiso", "detail": "No puede adjuntar boletas a un cobro de otro cobrador."},
                status=status.HTTP_403_FORBIDDEN,
            )

        with transaction.atomic():
            boleta = DocumentoNotificacionCliente.objects.create(
                uuid_origen_movil=uuid_movil,
                cobro=cobro,
                numero_referencia=v["numero_referencia"],
                canal_deposito=v.get("canal_deposito", GestionCobro.CANAL_BANCO),
                depositado_por=v.get("depositado_por", GestionCobro.DEPOSITADO_COBRADOR),
                observaciones=v.get("observaciones", ""),
                estado_validacion=DocumentoNotificacionCliente.VAL_PENDIENTE,
                creado_local_at=v.get("creado_local_at") or timezone.now(),
            )
            campos_cobro = []
            if cobro.metodo_pago == GestionCobro.METODO_EFECTIVO:
                cobro.metodo_pago = GestionCobro.METODO_BOLETA
                cobro.reclasificado_en = timezone.now()
                cobro.reclasificado_por = request.user
                campos_cobro.extend(["metodo_pago", "reclasificado_en", "reclasificado_por"])
            cobro.canal_deposito = boleta.canal_deposito
            cobro.depositado_por = boleta.depositado_por
            campos_cobro.extend(["canal_deposito", "depositado_por"])
            if cobro.estado_conversion == GestionCobro.CONV_SIN_CONVERTIR:
                cobro.estado_conversion = GestionCobro.CONV_EN_TRAMITE
                campos_cobro.append("estado_conversion")
            campos_cobro.append("actualizado_en")
            cobro.save(update_fields=list(dict.fromkeys(campos_cobro)))

            sincronizar_con_notificaciones_cliente(
                boleta,
                usuario_actor=request.user,
                crear_alerta_admin=True,
            )
            recalcular_cierre_caja(request.user, fecha=timezone.localtime(cobro.creado_local_at).date())

            data = DocumentoNotificacionSerializer(boleta).data
            data["already_exists"] = False
            guardar_respuesta_idempotente(request, status.HTTP_201_CREATED, data)

        return Response(data, status=status.HTTP_201_CREATED)


class SubirImagenBoletaAPIView(APIView):
    """
    POST /api/boletas/<boleta_id>/imagen/
    Endpoint dedicado para la cola separada de imágenes (UploadQueue) vía multipart/form-data.
    """

    permission_classes = [DispositivoActivoPermission]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, boleta_id):
        boleta = get_object_or_404(
            DocumentoNotificacionCliente.objects.select_related("cobro", "cobro__cliente"),
            id=boleta_id,
            cobro__cobrador=request.user,
        )

        archivo = (
            request.FILES.get("imagen")
            or request.FILES.get("file")
            or request.FILES.get("foto")
            or request.FILES.get("image")
            or request.FILES.get("boleta")
            or request.FILES.get("comprobante")
            or next(iter(request.FILES.values()), None)
        )
        if archivo is None:
            return Response(
                {"code": "imagen_requerida", "detail": "Debe adjuntar el archivo en el campo 'imagen' o 'file'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if archivo.size > MAX_IMAGE_BYTES:
            return Response(
                {"code": "imagen_muy_grande", "detail": "La imagen excede el tamaño máximo permitido de 10 MB."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        boleta.imagen = archivo
        boleta.save(update_fields=["imagen", "actualizado_en"])

        try:
            sincronizar_con_notificaciones_cliente(
                boleta,
                usuario_actor=request.user,
                crear_alerta_admin=False,
            )
        except Exception:
            pass

        try:
            send_telegram_boleta_movil(boleta, evento="PENDIENTE")
        except Exception:
            pass

        return Response(DocumentoNotificacionSerializer(boleta).data, status=status.HTTP_200_OK)


class ValidarBoletaAPIView(APIView):
    """
    POST /api/boletas/<boleta_id>/validar/
    Endpoint administrativo para aprobar o rechazar una boleta enviada desde campo.
    - VALIDAR  -> boleta VALIDADA, cobro CONVERTIDO + Payment en financings (por defecto).
    - RECHAZAR -> boleta RECHAZADA con motivo_rechazo, cobro vuelve a SIN_CONVERTIR.
    """

    permission_classes = [EsSupervisorMovilPermission]

    def post(self, request, boleta_id):
        boleta = get_object_or_404(
            DocumentoNotificacionCliente.objects.select_related(
                "cobro", "cobro__cobrador", "cobro__credito", "cobro__cliente", "cobro__sucursal"
            ),
            id=boleta_id,
        )

        serializer = ValidarBoletaSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        boleta, cobro, pago_creado = procesar_validacion_boleta(
            boleta=boleta,
            usuario_validador=request.user,
            accion=serializer.validated_data["accion"],
            motivo_rechazo=serializer.validated_data.get("motivo_rechazo", ""),
            crear_pago=serializer.validated_data.get("crear_pago", True),
            request=request,
        )

        return Response(
            {
                "pago_creado": pago_creado,
                "boleta": DocumentoNotificacionSerializer(boleta).data,
                "cobro": GestionCobroSerializer(cobro).data,
            },
            status=status.HTTP_200_OK,
        )


class SyncPullMovilAPIView(APIView):
    """
    GET /api/movil/sync/pull/?since=<ISO>
    Pull ligero tras procesar el outbox: devuelve cambios oficiales de cobros, boletas
    (validaciones/rechazos del servidor) y el CierreCajaCobrador oficial de hoy.
    """

    permission_classes = [DispositivoActivoPermission]
    throttle_scope = "movil_sync"

    def get(self, request):
        since = _parse_iso_datetime(request.query_params.get("since"))
        if since is None:
            since = timezone.now() - timedelta(days=7)

        cobros_qs = (
            GestionCobro.objects.filter(cobrador=request.user, actualizado_en__gte=since)
            .select_related("cliente", "credito", "cuota")
            .prefetch_related("documentos")
        )
        boletas_qs = DocumentoNotificacionCliente.objects.filter(
            cobro__cobrador=request.user,
            actualizado_en__gte=since,
        ).select_related("cobro", "cobro__cliente")

        ahora = timezone.localtime(timezone.now())
        cierre = recalcular_cierre_caja(request.user, fecha=ahora.date())

        return Response(
            {
                "server_time": ahora.isoformat(),
                "cobros": GestionCobroSerializer(cobros_qs, many=True).data,
                "boletas": DocumentoNotificacionSerializer(boletas_qs, many=True).data,
                "cierre_caja": CierreCajaSerializer(cierre).data,
            },
            status=status.HTTP_200_OK,
        )


class CierreCajaHoyAPIView(APIView):
    """
    GET /api/cierre-caja/hoy/?fecha=YYYY-MM-DD
    Devuelve el cierre de caja oficial calculado por el servidor para el cobrador autenticado.
    """

    permission_classes = [DispositivoActivoPermission]

    def get(self, request):
        ahora = timezone.localtime(timezone.now())
        fecha_raw = request.query_params.get("fecha")
        fecha_obj = parse_date(fecha_raw) if fecha_raw else ahora.date()
        if fecha_obj is None:
            fecha_obj = ahora.date()

        cierre = recalcular_cierre_caja(request.user, fecha=fecha_obj)
        return Response(
            {
                "server_time": ahora.isoformat(),
                "cierre_caja": CierreCajaSerializer(cierre).data,
            },
            status=status.HTTP_200_OK,
        )
