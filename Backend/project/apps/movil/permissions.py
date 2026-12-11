import uuid
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from .models import Dispositivo

ROLES_SUPERVISOR_MOVIL = {"Administrador", "Programador", "Secretari@"}


def validar_dispositivo_header(request, user, exigir_header: bool = False):
    """
    Valida el header `X-Device-Id` enviado por la app móvil.
    - Si el usuario está inactivo -> 403 `usuario_inactivo`.
    - Si el dispositivo existe y está revocado o pertenece a otro usuario -> 403 `dispositivo_revocado`.
    - Si `exigir_header=True` y falta o no es UUID válido -> 403 `dispositivo_no_registrado`.
    """
    if not getattr(user, "status", True):
        raise PermissionDenied(
            detail={"code": "usuario_inactivo", "detail": "La cuenta de usuario se encuentra inactiva."}
        )

    raw_device_id = (
        request.headers.get("X-Device-Id")
        or request.META.get("HTTP_X_DEVICE_ID")
        or ""
    ).strip()

    if not raw_device_id:
        if exigir_header:
            raise PermissionDenied(
                detail={
                    "code": "dispositivo_no_registrado",
                    "detail": "Falta el encabezado X-Device-Id requerido para clientes móviles.",
                }
            )
        return None

    try:
        device_uuid = uuid.UUID(raw_device_id)
    except ValueError:
        raise PermissionDenied(
            detail={"code": "dispositivo_invalido", "detail": "El encabezado X-Device-Id no es un UUID válido."}
        )

    # Si el equipo completo fue marcado como revocado en algún registro previo, bloquear
    if Dispositivo.objects.filter(device_id=device_uuid, revocado=True).exists():
        raise PermissionDenied(
            detail={
                "code": "dispositivo_revocado",
                "detail": "Este dispositivo ha sido revocado desde el panel administrativo.",
            }
        )

    dispositivo = Dispositivo.objects.filter(device_id=device_uuid, cobrador=user).first()
    if dispositivo is None:
        if exigir_header:
            raise PermissionDenied(
                detail={
                    "code": "dispositivo_no_registrado",
                    "detail": "El dispositivo no está vinculado a este usuario. Inicie sesión nuevamente.",
                }
            )
        return None

    if dispositivo.revocado:
        raise PermissionDenied(
            detail={
                "code": "dispositivo_revocado",
                "detail": "Este dispositivo ha sido revocado o no corresponde al usuario autenticado.",
            }
        )

    # Actualizar ultimo_acceso sin saturar escrituras (máx. cada 5 minutos)
    ahora = timezone.now()
    if not dispositivo.ultimo_acceso or (ahora - dispositivo.ultimo_acceso) > timedelta(minutes=5):
        Dispositivo.objects.filter(pk=dispositivo.pk).update(ultimo_acceso=ahora)

    request.dispositivo_movil = dispositivo
    return dispositivo


class DispositivoActivoPermission(BasePermission):
    """Permiso para endpoints móviles: exige usuario autenticado activo y dispositivo no revocado."""

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return False
        validar_dispositivo_header(request, user, exigir_header=False)
        return True


class EsSupervisorMovilPermission(BasePermission):
    """Permite acciones administrativas (validar/rechazar boletas y revocar dispositivos)."""

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated or not getattr(user, "status", True):
            return False
        if getattr(user, "is_superuser", False):
            return True
        role_name = getattr(getattr(user, "rol", None), "role_name", None)
        return role_name in ROLES_SUPERVISOR_MOVIL
