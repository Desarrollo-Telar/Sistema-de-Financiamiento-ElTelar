from datetime import datetime, time
from decimal import Decimal
import uuid

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.actividades.utils import log_user_action
from apps.customers.models import Cobranza, CreditCounselor
from apps.movil.permissions import DispositivoActivoPermission, ROLES_SUPERVISOR_MOVIL
from apps.movil.serializers import (
    CATALOGOS_COBRANZA_MOVIL,
    CobranzaMovilCreateSerializer,
    CobranzaMovilSerializer,
    CobranzaMovilUpdateSerializer,
)
from apps.movil.services import (
    buscar_respuesta_idempotente,
    guardar_respuesta_idempotente,
)
from apps.movil.views.ubicacion import registrar_puntos_ubicacion


def _resolver_asesor_para_cobranza(user, credito):
    asesor = CreditCounselor.objects.filter(usuario=user).first()
    if asesor is not None:
        return asesor
    if credito and getattr(credito, "asesor_de_credito_id", None):
        return credito.asesor_de_credito
    if credito and getattr(credito, "customer_id_id", None):
        asesor_cli = getattr(credito.customer_id, "new_asesor_credito", None)
        if asesor_cli is not None:
            return asesor_cli
    return None


def _combinar_fecha_seguimiento(fecha_seguimiento, fecha_promesa_pago):
    if fecha_seguimiento is not None:
        if timezone.is_naive(fecha_seguimiento):
            return timezone.make_aware(fecha_seguimiento, timezone.get_current_timezone())
        return fecha_seguimiento
    if fecha_promesa_pago is not None:
        dt = datetime.combine(fecha_promesa_pago, time(9, 0))
        return timezone.make_aware(dt, timezone.get_current_timezone())
    return None


def _registrar_gps_visita(request, latitud, longitud, capturado_en):
    if latitud is None or longitud is None:
        return
    disp = getattr(request, "dispositivo_movil", None)
    device_uuid = disp.device_id if disp else None
    if device_uuid is None:
        raw_dev = (request.headers.get("X-Device-Id") or "").strip()
        try:
            device_uuid = uuid.UUID(raw_dev) if raw_dev else None
        except ValueError:
            device_uuid = None

    registrar_puntos_ubicacion(
        user=request.user,
        dispositivo=disp,
        puntos=[
            {
                "latitud": latitud,
                "longitud": longitud,
                "evento": "PING",
                "capturado_en": capturado_en,
            }
        ],
        device_uuid=device_uuid,
    )


def _queryset_cobranzas_usuario(user, solo_mes_actual: bool = True):
    qs = Cobranza.objects.select_related(
        "credito",
        "credito__customer_id",
        "cuota",
        "asesor_credito",
    ).order_by("-fecha_gestion", "-id")

    asesor = CreditCounselor.objects.filter(usuario=user).first()
    if asesor is not None:
        qs = qs.filter(asesor_credito=asesor)
    else:
        qs = qs.filter(
            Q(asesor_credito__usuario=user)
            | Q(asesor_credito__isnull=True, historial__usuario=user)
        ).distinct()

    if solo_mes_actual:
        hoy = timezone.localtime(timezone.now()).date()
        qs = qs.filter(fecha_registro__year=hoy.year, fecha_registro__month=hoy.month)

    return qs


class CobranzaMovilListCreateAPIView(APIView):
    """
    GET  /api/movil/cobranzas/  -> Lista las gestiones de cobranza del cobrador/asesor.
    POST /api/movil/cobranzas/  -> Registra (o actualiza si ya existe pendiente para esa cuota)
                                   una gestión de cobranza en campo (promesa de pago, visita,
                                   reprogramación, etc.) con soporte de `Idempotency-Key` y GPS.
    """

    permission_classes = [DispositivoActivoPermission]
    throttle_scope = "movil_sync"

    def get(self, request):
        qs = _queryset_cobranzas_usuario(request.user)

        credito_id = request.query_params.get("credito_id")
        if credito_id:
            try:
                qs = qs.filter(credito_id=int(credito_id))
            except ValueError:
                pass

        estado = (request.query_params.get("estado") or "").strip().upper()
        if estado in ("PENDIENTE", "COMPLETADO", "INCUMPLIDO"):
            qs = qs.filter(estado_cobranza__iexact=estado)

        if (request.query_params.get("pendientes") or "").lower() in ("1", "true", "si"):
            qs = qs.filter(estado_cobranza__iexact="PENDIENTE")

        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(codigo_gestion__icontains=q)
                | Q(credito__codigo_credito__icontains=q)
                | Q(credito__customer_id__first_name__icontains=q)
                | Q(credito__customer_id__last_name__icontains=q)
                | Q(credito__customer_id__customer_code__icontains=q)
            )

        since_raw = request.query_params.get("since")
        if since_raw:
            dt = parse_datetime(since_raw)
            if dt is not None:
                if timezone.is_naive(dt):
                    dt = timezone.make_aware(dt, timezone.get_current_timezone())
                qs = qs.filter(fecha_actualizacion__gte=timezone.localtime(dt).date())

        cobranzas = list(qs[:200])
        return Response(
            {
                "server_time": timezone.localtime(timezone.now()).isoformat(),
                "total": len(cobranzas),
                "catalogos": CATALOGOS_COBRANZA_MOVIL,
                "cobranzas": CobranzaMovilSerializer(cobranzas, many=True).data,
            },
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        cached = buscar_respuesta_idempotente(request)
        if cached is not None:
            return cached

        serializer = CobranzaMovilCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        credito = v["credito_obj"]
        cuota = v["cuota_obj"]
        asesor = _resolver_asesor_para_cobranza(request.user, credito)

        fecha_gestion = v.get("fecha_gestion") or timezone.now()
        if timezone.is_naive(fecha_gestion):
            fecha_gestion = timezone.make_aware(fecha_gestion, timezone.get_current_timezone())

        fecha_promesa = v.get("fecha_promesa_pago")
        fecha_seguimiento = _combinar_fecha_seguimiento(v.get("fecha_seguimiento"), fecha_promesa)
        if fecha_promesa is None and fecha_seguimiento is not None:
            fecha_promesa = timezone.localtime(fecha_seguimiento).date()

        fecha_limite_cuota = None
        if cuota.fecha_limite:
            fecha_limite_cuota = (
                timezone.localtime(cuota.fecha_limite).date()
                if timezone.is_aware(cuota.fecha_limite)
                else cuota.fecha_limite.date()
            )
        elif cuota.due_date:
            fecha_limite_cuota = (
                timezone.localtime(cuota.due_date).date()
                if timezone.is_aware(cuota.due_date)
                else cuota.due_date.date()
            )

        monto_pendiente = v.get("monto_pendiente")
        if monto_pendiente is None:
            monto_pendiente = cuota.saldo_pendiente if (cuota.saldo_pendiente or 0) > 0 else (cuota.installment or Decimal("0.00"))
        interes_pendiente = v.get("interes_pendiente")
        if interes_pendiente is None:
            interes_pendiente = cuota.interest or Decimal("0.00")
        mora_pendiente = v.get("mora_pendiente")
        if mora_pendiente is None:
            mora_pendiente = cuota.mora or Decimal("0.00")

        telefono = (v.get("telefono_contacto") or "").strip()
        if not telefono and credito.customer_id_id:
            telefono = (credito.customer_id.telephone or "").strip()
        if not telefono:
            telefono = "N/A"

        observaciones = (v.get("observaciones") or "").strip()
        estado_cobranza = (v.get("estado_cobranza") or "PENDIENTE").upper()

        existente = None
        if v.get("actualizar_existente", True):
            hoy_local = timezone.localtime(timezone.now()).date()
            existente = (
                Cobranza.objects.filter(
                    credito=credito,
                    cuota=cuota,
                    estado_cobranza__iexact="PENDIENTE",
                    fecha_registro__year=hoy_local.year,
                    fecha_registro__month=hoy_local.month,
                )
                .order_by("-id")
                .first()
            )

        creada = existente is None
        with transaction.atomic():
            if existente is not None:
                existente.asesor_credito = asesor or existente.asesor_credito
                existente.tipo_cobranza = v["tipo_cobranza"]
                existente.tipo_gestion = v["tipo_gestion"]
                existente.resultado = v["resultado"]
                existente.estado_cobranza = estado_cobranza
                existente.fecha_gestion = fecha_gestion
                existente.fecha_promesa_pago = fecha_promesa
                existente.fecha_seguimiento = fecha_seguimiento
                existente.monto_pendiente = monto_pendiente
                existente.interes_pendiente = interes_pendiente
                existente.mora_pendiente = mora_pendiente
                existente.fecha_limite_cuota = fecha_limite_cuota
                existente.telefono_contacto = telefono
                if observaciones:
                    existente.observaciones = observaciones
                existente.fecha_actualizacion = timezone.localdate()
                existente._usuario_actor = request.user
                existente.save()
                cobranza = existente
            else:
                cobranza = Cobranza(
                    credito=credito,
                    asesor_credito=asesor,
                    cuota=cuota,
                    tipo_cobranza=v["tipo_cobranza"],
                    tipo_gestion=v["tipo_gestion"],
                    resultado=v["resultado"],
                    estado_cobranza=estado_cobranza,
                    fecha_gestion=fecha_gestion,
                    fecha_promesa_pago=fecha_promesa,
                    fecha_seguimiento=fecha_seguimiento,
                    monto_pendiente=monto_pendiente,
                    interes_pendiente=interes_pendiente,
                    mora_pendiente=mora_pendiente,
                    fecha_limite_cuota=fecha_limite_cuota,
                    telefono_contacto=telefono,
                    observaciones=observaciones,
                    fecha_actualizacion=timezone.localdate(),
                )
                cobranza._usuario_actor = request.user
                cobranza.save()

            _registrar_gps_visita(request, v.get("latitud"), v.get("longitud"), fecha_gestion)

            http_status = status.HTTP_201_CREATED if creada else status.HTTP_200_OK
            payload = {
                "creada": creada,
                "cobranza": CobranzaMovilSerializer(cobranza).data,
            }
            guardar_respuesta_idempotente(request, http_status, payload)

        try:
            log_user_action(
                user=request.user,
                action="COBRANZA_MOVIL_CREADA" if creada else "COBRANZA_MOVIL_ACTUALIZADA",
                details=(
                    f"Gestión de cobranza #{cobranza.id} ({cobranza.resultado}) "
                    f"para crédito {credito.codigo_credito or credito.id} · "
                    f"Promesa: {cobranza.fecha_promesa_pago or 'N/A'}."
                ),
                request=request,
                category_name="Cobranza",
                metadata={
                    "cobranza_id": cobranza.id,
                    "credito_id": credito.id,
                    "cuota_id": cuota.id,
                    "resultado": cobranza.resultado,
                    "fecha_promesa_pago": str(cobranza.fecha_promesa_pago) if cobranza.fecha_promesa_pago else None,
                },
            )
        except Exception:
            pass

        return Response(payload, status=http_status)


class CobranzaMovilDetailUpdateAPIView(APIView):
    """
    GET    /api/movil/cobranzas/<pk>/  -> Detalle de una gestión de cobranza.
    PATCH  /api/movil/cobranzas/<pk>/  -> Registra seguimiento o reprogramación de pago.
    DELETE /api/movil/cobranzas/<pk>/  -> Elimina una gestión de cobranza no completada
                                          (conservando respaldo en `HistorialCobranza`).
    """

    permission_classes = [DispositivoActivoPermission]
    throttle_scope = "movil_sync"

    def _get_cobranza(self, request, pk):
        return get_object_or_404(
            _queryset_cobranzas_usuario(request.user, solo_mes_actual=False),
            pk=pk,
        )

    def get(self, request, pk):
        cobranza = self._get_cobranza(request, pk)
        return Response(CobranzaMovilSerializer(cobranza).data, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        cached = buscar_respuesta_idempotente(request)
        if cached is not None:
            return cached

        cobranza = self._get_cobranza(request, pk)
        serializer = CobranzaMovilUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        with transaction.atomic():
            for campo in (
                "tipo_cobranza",
                "tipo_gestion",
                "resultado",
                "estado_cobranza",
                "telefono_contacto",
                "observaciones",
            ):
                if campo in v:
                    setattr(cobranza, campo, v[campo])

            fecha_gestion = v.get("fecha_gestion") or timezone.now()
            if timezone.is_naive(fecha_gestion):
                fecha_gestion = timezone.make_aware(fecha_gestion, timezone.get_current_timezone())
            cobranza.fecha_gestion = fecha_gestion

            if "fecha_promesa_pago" in v:
                cobranza.fecha_promesa_pago = v["fecha_promesa_pago"]
            if "fecha_seguimiento" in v:
                cobranza.fecha_seguimiento = _combinar_fecha_seguimiento(v["fecha_seguimiento"], None)
            elif "fecha_promesa_pago" in v and v["fecha_promesa_pago"] is not None:
                cobranza.fecha_seguimiento = _combinar_fecha_seguimiento(None, v["fecha_promesa_pago"])

            cobranza.fecha_actualizacion = timezone.localdate()
            cobranza.save()

            _registrar_gps_visita(request, v.get("latitud"), v.get("longitud"), fecha_gestion)

            payload = {
                "creada": False,
                "cobranza": CobranzaMovilSerializer(cobranza).data,
            }
            guardar_respuesta_idempotente(request, status.HTTP_200_OK, payload)

        return Response(payload, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        cached = buscar_respuesta_idempotente(request)
        if cached is not None:
            return cached

        cobranza = self._get_cobranza(request, pk)
        if (cobranza.estado_cobranza or "").upper() == "COMPLETADO":
            return Response(
                {
                    "code": "cobranza_completada",
                    "detail": "No se puede eliminar una gestión de cobranza que ya está completada.",
                },
                status=status.HTTP_409_CONFLICT,
            )

        info_log = {
            "cobranza_id": cobranza.id,
            "codigo_gestion": cobranza.codigo_gestion,
            "credito_id": cobranza.credito_id,
            "cuota_id": cobranza.cuota_id,
            "resultado": cobranza.resultado,
            "estado_cobranza": cobranza.estado_cobranza,
        }

        with transaction.atomic():
            cobranza._usuario_actor = request.user
            cobranza.delete()
            payload = {
                "eliminada": True,
                "id": pk,
                "detail": "Gestión de cobranza eliminada correctamente.",
            }
            guardar_respuesta_idempotente(request, status.HTTP_200_OK, payload)

        try:
            log_user_action(
                user=request.user,
                action="COBRANZA_MOVIL_ELIMINADA",
                details=f"Se eliminó la gestión de cobranza #{pk} ({info_log['codigo_gestion'] or 'sin código'}).",
                request=request,
                category_name="Cobranza",
                metadata=info_log,
            )
        except Exception:
            pass

        return Response(payload, status=status.HTTP_200_OK)
