from datetime import datetime, time
import uuid

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.models import User
from apps.movil.models import Dispositivo, UbicacionCobrador
from apps.movil.permissions import (
    DispositivoActivoPermission,
    EsSupervisorMovilPermission,
)
from apps.movil.serializers import (
    UbicacionCobradorSerializer,
    UbicacionInputSerializer,
)

MAX_BATCH_UBICACIONES = 200
MINUTOS_EN_LINEA = 10
MINUTOS_RECIENTE = 60


def registrar_puntos_ubicacion(user, dispositivo, puntos: list[dict], device_uuid=None) -> tuple[int, UbicacionCobrador | None]:
    """
    Persiste uno o varios puntos GPS en `UbicacionCobrador` y actualiza la última posición
    en `Dispositivo` únicamente si el punto más reciente supera `ultima_ubicacion_at`.
    """
    if not puntos:
        return 0, None

    dev_id = dispositivo.device_id if dispositivo is not None else device_uuid
    tz = timezone.get_current_timezone()
    ahora = timezone.now()

    objetos = []
    mas_reciente = None

    for item in puntos:
        capturado = item.get("capturado_en") or ahora
        if timezone.is_naive(capturado):
            capturado = timezone.make_aware(capturado, tz)

        obj = UbicacionCobrador(
            cobrador=user,
            dispositivo=dispositivo,
            device_id=dev_id,
            latitud=item["latitud"],
            longitud=item["longitud"],
            precision_metros=item.get("precision_metros"),
            velocidad_mps=item.get("velocidad_mps"),
            bateria_porcentaje=item.get("bateria_porcentaje"),
            evento=item.get("evento") or UbicacionCobrador.EVENTO_PING,
            capturado_en=capturado,
        )
        objetos.append(obj)
        if mas_reciente is None or obj.capturado_en >= mas_reciente.capturado_en:
            mas_reciente = obj

    with transaction.atomic():
        UbicacionCobrador.objects.bulk_create(objetos)

        if dispositivo is not None and mas_reciente is not None:
            if (
                dispositivo.ultima_ubicacion_at is None
                or mas_reciente.capturado_en >= dispositivo.ultima_ubicacion_at
            ):
                dispositivo.ultima_latitud = mas_reciente.latitud
                dispositivo.ultima_longitud = mas_reciente.longitud
                dispositivo.ultima_precision_metros = mas_reciente.precision_metros
                if mas_reciente.bateria_porcentaje is not None:
                    dispositivo.ultima_bateria = mas_reciente.bateria_porcentaje
                dispositivo.ultima_ubicacion_at = mas_reciente.capturado_en
                dispositivo.save(
                    update_fields=[
                        "ultima_latitud",
                        "ultima_longitud",
                        "ultima_precision_metros",
                        "ultima_bateria",
                        "ultima_ubicacion_at",
                        "ultimo_acceso",
                    ]
                )

    return len(objetos), mas_reciente


def construir_snapshot_ubicaciones_activas(solo_activos_min: int | None = None) -> list[dict]:
    """
    Construye el listado en vivo de todos los dispositivos no revocados con ubicación registrada.
    Clasifica cada cobrador como EN_LINEA (<=10 min), RECIENTE (<=60 min) o INACTIVO.
    """
    ahora = timezone.now()
    qs = (
        Dispositivo.objects.filter(
            revocado=False,
            ultima_latitud__isnull=False,
            ultima_longitud__isnull=False,
            ultima_ubicacion_at__isnull=False,
        )
        .select_related("cobrador", "cobrador__rol", "cobrador__sucursal")
        .order_by("-ultima_ubicacion_at")
    )

    resultado = []
    for disp in qs:
        diff_seg = max(0, int((ahora - disp.ultima_ubicacion_at).total_seconds()))
        diff_min = diff_seg // 60

        if solo_activos_min is not None and diff_min > solo_activos_min:
            continue

        if diff_min <= MINUTOS_EN_LINEA:
            estado_presencia = "EN_LINEA"
        elif diff_min <= MINUTOS_RECIENTE:
            estado_presencia = "RECIENTE"
        else:
            estado_presencia = "INACTIVO"

        resultado.append(
            {
                "dispositivo_id": disp.id,
                "device_id": str(disp.device_id),
                "equipo": disp.nombre or "Equipo móvil",
                "cobrador_id": disp.cobrador_id,
                "cobrador_username": disp.cobrador.username,
                "cobrador_nombre": disp.cobrador.get_full_name(),
                "rol": getattr(getattr(disp.cobrador, "rol", None), "role_name", "") or "",
                "sucursal": getattr(getattr(disp.cobrador, "sucursal", None), "nombre", "") or "",
                "latitud": float(disp.ultima_latitud),
                "longitud": float(disp.ultima_longitud),
                "precision_metros": disp.ultima_precision_metros,
                "bateria_porcentaje": disp.ultima_bateria,
                "ultima_ubicacion_at": timezone.localtime(disp.ultima_ubicacion_at).isoformat(),
                "ultima_ubicacion_fmt": timezone.localtime(disp.ultima_ubicacion_at).strftime("%d/%m/%Y %H:%M:%S"),
                "minutos_desde_ultimo_ping": diff_min,
                "estado_presencia": estado_presencia,
                "google_maps_url": disp.google_maps_url,
            }
        )
    return resultado


class RegistrarUbicacionMovilAPIView(APIView):
    """
    POST /api/movil/ubicacion/
    Recibe un punto GPS individual o un lote `{"ubicaciones": [...]}` sincronizado desde offline.
    """

    permission_classes = [DispositivoActivoPermission]
    throttle_scope = "movil_sync"

    def post(self, request):
        if isinstance(request.data, dict) and "ubicaciones" in request.data:
            raw_list = request.data.get("ubicaciones")
            if not isinstance(raw_list, list) or len(raw_list) == 0:
                return Response(
                    {"code": "lote_vacio", "detail": "Debe enviar al menos una ubicación en 'ubicaciones'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if len(raw_list) > MAX_BATCH_UBICACIONES:
                return Response(
                    {
                        "code": "lote_muy_grande",
                        "detail": f"El máximo permitido por envío es de {MAX_BATCH_UBICACIONES} ubicaciones.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            serializer = UbicacionInputSerializer(data=raw_list, many=True)
            serializer.is_valid(raise_exception=True)
            puntos = serializer.validated_data
        else:
            serializer = UbicacionInputSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            puntos = [serializer.validated_data]

        disp = getattr(request, "dispositivo_movil", None)
        dev_uuid = disp.device_id if disp else None
        if disp is None:
            raw_dev = (request.headers.get("X-Device-Id") or "").strip()
            try:
                dev_uuid = uuid.UUID(raw_dev) if raw_dev else None
            except ValueError:
                dev_uuid = None
            if dev_uuid:
                disp = Dispositivo.objects.filter(cobrador=request.user, device_id=dev_uuid).first()

        guardados, ultimo = registrar_puntos_ubicacion(
            user=request.user,
            dispositivo=disp,
            puntos=puntos,
            device_uuid=dev_uuid,
        )

        ahora = timezone.localtime(timezone.now())
        return Response(
            {
                "ok": True,
                "registrados": guardados,
                "server_time": ahora.isoformat(),
                "ultima_ubicacion": (
                    {
                        "latitud": float(ultimo.latitud),
                        "longitud": float(ultimo.longitud),
                        "capturado_en": timezone.localtime(ultimo.capturado_en).isoformat(),
                        "google_maps_url": ultimo.google_maps_url,
                    }
                    if ultimo
                    else None
                ),
            },
            status=status.HTTP_201_CREATED,
        )


class UbicacionesActivasAPIView(APIView):
    """
    GET /api/movil/ubicaciones/activas/
    Devuelve la última ubicación conocida de cada cobrador/dispositivo activo (para mapa en vivo).
    Soporta `?minutos=60` para filtrar únicamente quienes reportaron recientemente.
    """

    permission_classes = [EsSupervisorMovilPermission]

    def get(self, request):
        minutos_raw = request.query_params.get("minutos")
        solo_min = None
        if minutos_raw:
            try:
                solo_min = max(1, int(minutos_raw))
            except ValueError:
                solo_min = None

        datos = construir_snapshot_ubicaciones_activas(solo_activos_min=solo_min)
        ahora = timezone.localtime(timezone.now())
        return Response(
            {
                "server_time": ahora.isoformat(),
                "total": len(datos),
                "en_linea": sum(1 for d in datos if d["estado_presencia"] == "EN_LINEA"),
                "ubicaciones": datos,
            },
            status=status.HTTP_200_OK,
        )


class RutaCobradorAPIView(APIView):
    """
    GET /api/movil/ubicaciones/ruta/<cobrador_id>/?fecha=YYYY-MM-DD
    Devuelve el recorrido GPS cronológico de un cobrador para una fecha dada.
    """

    permission_classes = [EsSupervisorMovilPermission]

    def get(self, request, cobrador_id):
        cobrador = get_object_or_404(User, id=cobrador_id)
        tz = timezone.get_current_timezone()
        hoy = timezone.localtime(timezone.now(), tz).date()

        fecha_raw = request.query_params.get("fecha")
        fecha_obj = parse_date(fecha_raw) if fecha_raw else hoy
        if fecha_obj is None:
            fecha_obj = hoy

        inicio = timezone.make_aware(datetime.combine(fecha_obj, time.min), tz)
        fin = timezone.make_aware(datetime.combine(fecha_obj, time.max), tz)

        puntos_qs = UbicacionCobrador.objects.filter(
            cobrador=cobrador,
            capturado_en__range=(inicio, fin),
        ).order_by("capturado_en")[:500]

        return Response(
            {
                "cobrador_id": cobrador.id,
                "cobrador_nombre": cobrador.get_full_name(),
                "fecha": fecha_obj.isoformat(),
                "total_puntos": puntos_qs.count(),
                "puntos": UbicacionCobradorSerializer(puntos_qs, many=True).data,
            },
            status=status.HTTP_200_OK,
        )
