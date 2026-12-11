from datetime import date, datetime, timedelta
from decimal import Decimal
import uuid

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.customers.models import CreditCounselor
from apps.financings.models import Credit, PaymentPlan
from project.telegram_bot import send_telegram_boleta_movil

from apps.movil.models import (
    DocumentoNotificacionCliente,
    GestionCobro,
)
from apps.movil.permissions import (
    DispositivoActivoPermission,
    EsSupervisorMovilPermission,
)
from apps.movil.serializers import (
    CierreCajaSerializer,
    DocumentoNotificacionCreateSerializer,
    DocumentoNotificacionSerializer,
    GestionCobroCreateSerializer,
    GestionCobroSerializer,
    ValidarBoletaSerializer,
)
from apps.movil.services import (
    buscar_respuesta_idempotente,
    guardar_respuesta_idempotente,
    procesar_validacion_boleta,
    recalcular_cierre_caja,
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


class CarteraMovilAPIView(APIView):
    """
    GET /api/movil/cartera/
    Descarga los clientes, créditos vigentes y cuotas pendientes asignados al cobrador/sucursal
    para poblar la base de datos cifrada local (Drift) y operar 100% sin conexión.
    """

    permission_classes = [DispositivoActivoPermission]

    def get(self, request):
        user = request.user
        role_name = getattr(getattr(user, "rol", None), "role_name", "") or ""

        creditos_qs = Credit.objects.filter(is_paid_off=False).select_related(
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

        updated_after = _parse_iso_datetime(request.query_params.get("updated_after"))
        if updated_after is not None:
            creditos_qs = creditos_qs.filter(fecha_actualizacion__gte=updated_after.date())

        creditos = list(creditos_qs.order_by("id"))
        credit_ids = [c.id for c in creditos]

        cuotas_qs = (
            PaymentPlan.objects.filter(credit_id_id__in=credit_ids, status=False)
            .order_by("credit_id_id", "mes", "due_date")
        )

        clientes_map = {}
        creditos_data = []
        for cred in creditos:
            cli = cred.customer_id
            if cli and cli.id not in clientes_map:
                clientes_map[cli.id] = {
                    "id": cli.id,
                    "codigo_cliente": cli.customer_code,
                    "nombre": cli.get_full_name(),
                    "telefono": cli.telephone or "",
                    "nit": cli.number_nit or "CF",
                    "identificacion": cli.identification_number or "",
                }

            creditos_data.append(
                {
                    "id": cred.id,
                    "codigo_credito": cred.codigo_credito or f"CRED-{cred.id}",
                    "cliente_id": cred.customer_id_id,
                    "sucursal_id": cred.sucursal_id,
                    "monto_centavos": _decimal_a_centavos(cred.monto),
                    "saldo_actual_centavos": _decimal_a_centavos(cred.saldo_actual),
                    "saldo_pendiente_centavos": _decimal_a_centavos(cred.saldo_pendiente),
                    "plazo": cred.plazo,
                    "forma_de_pago": cred.forma_de_pago,
                    "estado_judicial": cred.estado_judicial,
                }
            )

        cuotas_data = []
        for cuota in cuotas_qs:
            cuotas_data.append(
                {
                    "id": cuota.id,
                    "credito_id": cuota.credit_id_id,
                    "mes": cuota.mes,
                    "fecha_vencimiento": cuota.due_date.isoformat() if cuota.due_date else None,
                    "fecha_limite": cuota.fecha_limite.isoformat() if cuota.fecha_limite else None,
                    "cuota_centavos": _decimal_a_centavos(cuota.installment),
                    "capital_centavos": _decimal_a_centavos(cuota.principal),
                    "interes_centavos": _decimal_a_centavos(cuota.interest),
                    "mora_centavos": _decimal_a_centavos(cuota.mora),
                    "saldo_pendiente_centavos": _decimal_a_centavos(cuota.saldo_pendiente),
                    "cuota_vencida": cuota.cuota_vencida,
                    "pagada": cuota.status,
                }
            )

        ahora = timezone.localtime(timezone.now())
        return Response(
            {
                "server_time": ahora.isoformat(),
                "clientes": list(clientes_map.values()),
                "creditos": creditos_data,
                "cuotas": cuotas_data,
            },
            status=status.HTTP_200_OK,
        )


class GestionCobroListCreateAPIView(APIView):
    """
    GET /api/cobros/   -> Lista los cobros del cobrador autenticado.
    POST /api/cobros/  -> Crea un cobro de forma idempotente (`uuid_origen_movil` + `Idempotency-Key`).
    """

    permission_classes = [DispositivoActivoPermission]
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

        with transaction.atomic():
            cobro = GestionCobro.objects.create(
                uuid_origen_movil=uuid_movil,
                cobrador=request.user,
                device_id=device_uuid,
                sucursal=getattr(v["credito_obj"], "sucursal", None) or getattr(request.user, "sucursal", None),
                cliente=v["cliente_obj"],
                credito=v["credito_obj"],
                cuota=v["cuota_obj"],
                monto_centavos=v["monto_centavos"],
                metodo_pago=v["metodo_pago"],
                metodo_pago_original=v["metodo_pago_original"],
                estado_conversion=GestionCobro.CONV_SIN_CONVERTIR,
                observaciones=v.get("observaciones", ""),
                latitud=v.get("latitud"),
                longitud=v.get("longitud"),
                creado_local_at=creado_local,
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

        return Response(data, status=status.HTTP_201_CREATED)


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
                estado_validacion=DocumentoNotificacionCliente.VAL_PENDIENTE,
                creado_local_at=v.get("creado_local_at") or timezone.now(),
            )
            if cobro.estado_conversion == GestionCobro.CONV_SIN_CONVERTIR:
                cobro.estado_conversion = GestionCobro.CONV_EN_TRAMITE
                cobro.save(update_fields=["estado_conversion", "actualizado_en"])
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

        archivo = request.FILES.get("imagen") or request.FILES.get("file")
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
