import uuid
from datetime import date, datetime, time

from django.db.models import Sum
from django.utils import timezone
from rest_framework.response import Response

from apps.users.models import PermisoUsuario
from .models import CierreCajaCobrador, GestionCobro, OperacionIdempotente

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
