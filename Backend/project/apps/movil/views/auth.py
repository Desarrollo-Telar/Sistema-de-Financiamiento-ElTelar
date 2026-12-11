import uuid

from django.conf import settings
from django.contrib.auth import authenticate
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.actividades.utils import log_user_action
from apps.users.models import User
from project.send_mail import send_email_user_conect_or_disconect
from project.telegram_bot import send_telegram_dispositivo_revocado

from apps.movil.models import Dispositivo
from apps.movil.permissions import (
    DispositivoActivoPermission,
    EsSupervisorMovilPermission,
    validar_dispositivo_header,
)
from apps.movil.serializers import (
    DispositivoSerializer,
    LoginMovilSerializer,
    LogoutMovilSerializer,
    PerfilMovilSerializer,
    RefreshMovilSerializer,
    RegistrarPinMovilSerializer,
)


def _offline_max_horas() -> int:
    return int(getattr(settings, "OFFLINE_MAX_HORAS", 72))


def _serializar_estado_pin(disp: Dispositivo | None) -> dict:
    if disp is None:
        return {
            "configurado": False,
            "requiere_cambio": False,
            "pin_salt": "",
            "pin_hash": "",
        }
    return {
        "configurado": disp.tiene_pin,
        "requiere_cambio": bool(disp.requiere_cambio_pin),
        "pin_salt": disp.pin_salt if disp.tiene_pin else "",
        "pin_hash": disp.pin_hash if disp.tiene_pin else "",
    }


class LoginMovilAPIView(APIView):
    """
    POST /api/auth/login/
    Inicio de sesión online para la app móvil Flutter.
    Vincula `(cobrador, device_id)`, valida revocación y devuelve el estado del PIN
    (salt + hash PBKDF2) para evitar pedir "Crear PIN" en cada nuevo inicio de sesión.
    """

    permission_classes = [AllowAny]
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginMovilSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        username = serializer.validated_data["usuario"]
        password = serializer.validated_data["password"]
        device_id = serializer.validated_data["device_id"]
        nombre_equipo = serializer.validated_data["nombre_equipo"]

        user = authenticate(request=request, username=username, password=password)
        if not user:
            return Response(
                {"code": "credenciales_invalidas", "detail": "Usuario o contraseña incorrectos."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not getattr(user, "status", True):
            return Response(
                {"code": "usuario_inactivo", "detail": "La cuenta de usuario se encuentra inactiva."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Si el equipo físico fue revocado (ej. robo o pérdida), bloquear login
        if Dispositivo.objects.filter(device_id=device_id, revocado=True).exists():
            return Response(
                {
                    "code": "dispositivo_revocado",
                    "detail": "Este dispositivo ha sido revocado desde el panel administrativo.",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        disp, created = Dispositivo.objects.get_or_create(
            cobrador=user,
            device_id=device_id,
            defaults={"nombre": nombre_equipo},
        )

        if disp.revocado:
            return Response(
                {
                    "code": "dispositivo_revocado",
                    "detail": "Este dispositivo está revocado para este usuario.",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        update_fields = ["ultimo_acceso"]
        if nombre_equipo and disp.nombre != nombre_equipo:
            disp.nombre = nombre_equipo
            update_fields.append("nombre")
        disp.save(update_fields=update_fields)

        refresh = RefreshToken.for_user(user)
        refresh["device_id"] = str(device_id)

        ahora = timezone.localtime(timezone.now())
        try:
            send_email_user_conect_or_disconect(user, ahora, "INGRESADO AL SISTEMA (APP MÓVIL)")
        except Exception:
            pass

        try:
            log_user_action(
                user=user,
                action="LOGIN_MOVIL",
                details=f"Inicio de sesión móvil desde dispositivo {disp.nombre or disp.device_id}.",
                request=request,
                category_name="Autenticación",
                metadata={"device_id": str(device_id), "nuevo_dispositivo": created},
            )
        except Exception:
            pass

        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "server_time": ahora.isoformat(),
                "offline_max_horas": _offline_max_horas(),
                "pin": _serializar_estado_pin(disp),
                "usuario": PerfilMovilSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )


class RegistrarPinMovilAPIView(APIView):
    """
    POST /api/auth/pin/
    Guarda el verificador PBKDF2 (`pin_salt` + `pin_hash`) en el vínculo `(usuario, dispositivo)`.
    El PIN nunca viaja ni se almacena en texto plano.
    """

    permission_classes = [DispositivoActivoPermission]

    def post(self, request):
        serializer = RegistrarPinMovilSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        disp = getattr(request, "dispositivo_movil", None)
        if disp is None:
            raw_device = serializer.validated_data.get("device_id") or (
                request.headers.get("X-Device-Id") or ""
            ).strip()
            if not raw_device:
                return Response(
                    {"code": "dispositivo_requerido", "detail": "Debe enviar X-Device-Id o device_id."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                dev_uuid = raw_device if isinstance(raw_device, uuid.UUID) else uuid.UUID(str(raw_device))
            except ValueError:
                return Response(
                    {"code": "dispositivo_invalido", "detail": "device_id no es un UUID válido."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            disp = Dispositivo.objects.filter(cobrador=request.user, device_id=dev_uuid).first()
            if disp is None or disp.revocado:
                return Response(
                    {"code": "dispositivo_revocado", "detail": "Dispositivo no registrado o revocado."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        disp.pin_salt = serializer.validated_data["pin_salt"]
        disp.pin_hash = serializer.validated_data["pin_hash"]
        disp.pin_configurado_en = timezone.now()
        disp.requiere_cambio_pin = False
        disp.save(update_fields=["pin_salt", "pin_hash", "pin_configurado_en", "requiere_cambio_pin"])

        try:
            log_user_action(
                user=request.user,
                action="CONFIGURAR_PIN_MOVIL",
                details=f"PIN offline configurado en dispositivo {disp.nombre or disp.device_id}.",
                request=request,
                category_name="Seguridad",
                metadata={"dispositivo_id": disp.id, "device_id": str(disp.device_id)},
            )
        except Exception:
            pass

        return Response(
            {
                "detail": "PIN guardado correctamente para este dispositivo.",
                "pin": _serializar_estado_pin(disp),
            },
            status=status.HTTP_200_OK,
        )


class RefreshMovilAPIView(APIView):
    """
    POST /api/auth/refresh/
    Renueva el token de acceso JWT SIN rotar el refresh token y valida revocación del dispositivo.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RefreshMovilSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        raw_refresh = serializer.validated_data["refresh"]
        try:
            token = RefreshToken(raw_refresh)
        except TokenError:
            return Response(
                {"code": "token_invalido", "detail": "El refresh token es inválido o ha expirado."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        user_id = token.get("user_id")
        user = User.objects.filter(id=user_id).select_related("rol", "sucursal").first()
        if user is None or not getattr(user, "status", True):
            return Response(
                {"code": "usuario_inactivo", "detail": "Usuario inactivo o no encontrado."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        validar_dispositivo_header(request, user, exigir_header=False)
        token_device_id = token.get("device_id")
        if token_device_id:
            if Dispositivo.objects.filter(device_id=token_device_id, revocado=True).exists():
                return Response(
                    {"code": "dispositivo_revocado", "detail": "El dispositivo ha sido revocado."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        ahora = timezone.localtime(timezone.now())
        return Response(
            {
                "access": str(token.access_token),
                "server_time": ahora.isoformat(),
                "offline_max_horas": _offline_max_horas(),
            },
            status=status.HTTP_200_OK,
        )


class MeMovilAPIView(APIView):
    """
    GET /api/auth/me/
    Devuelve perfil, rol, sucursal, permisos, estado del PIN, `server_time` y `offline_max_horas`.
    """

    permission_classes = [DispositivoActivoPermission]

    def get(self, request):
        ahora = timezone.localtime(timezone.now())
        disp = getattr(request, "dispositivo_movil", None)
        return Response(
            {
                "server_time": ahora.isoformat(),
                "offline_max_horas": _offline_max_horas(),
                "pin": _serializar_estado_pin(disp),
                "usuario": PerfilMovilSerializer(request.user).data,
            },
            status=status.HTTP_200_OK,
        )


class LogoutMovilAPIView(APIView):
    """
    POST /api/auth/logout/
    Invalida el refresh token del dispositivo y registra cierre de sesión.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutMovilSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        raw_refresh = serializer.validated_data.get("refresh") or ""
        if raw_refresh:
            try:
                token = RefreshToken(raw_refresh)
                token.blacklist()
            except Exception:
                pass

        ahora = timezone.localtime(timezone.now())
        try:
            send_email_user_conect_or_disconect(request.user, ahora, "SALIDO DEL SISTEMA (APP MÓVIL)")
        except Exception:
            pass

        try:
            log_user_action(
                user=request.user,
                action="LOGOUT_MOVIL",
                details="Cierre de sesión desde app móvil.",
                request=request,
                category_name="Autenticación",
            )
        except Exception:
            pass

        return Response(
            {"detail": "Sesión cerrada correctamente."},
            status=status.HTTP_200_OK,
        )


class DispositivosListAPIView(APIView):
    """
    GET /api/movil/dispositivos/
    Lista los dispositivos móviles registrados (solo Administradores / Programadores / Secretari@).
    """

    permission_classes = [EsSupervisorMovilPermission]

    def get(self, request):
        qs = Dispositivo.objects.select_related("cobrador").all()
        cobrador_id = request.query_params.get("cobrador_id")
        if cobrador_id:
            qs = qs.filter(cobrador_id=cobrador_id)
        revocado = request.query_params.get("revocado")
        if revocado in ("true", "1"):
            qs = qs.filter(revocado=True)
        elif revocado in ("false", "0"):
            qs = qs.filter(revocado=False)

        return Response(DispositivoSerializer(qs, many=True).data, status=status.HTTP_200_OK)


class RevocarDispositivoAPIView(APIView):
    """
    POST /api/movil/dispositivos/<pk>/revocar/
    Revoca (o reactiva si se pasa `{"revocado": false}`) un dispositivo móvil.
    """

    permission_classes = [EsSupervisorMovilPermission]

    def post(self, request, pk):
        disp = get_object_or_404(Dispositivo.objects.select_related("cobrador"), pk=pk)
        revocar = request.data.get("revocado", True)
        if isinstance(revocar, str):
            revocar = revocar.lower() not in ("false", "0", "no")

        disp.revocado = bool(revocar)
        disp.revocado_en = timezone.now() if disp.revocado else None
        disp.revocado_por = request.user if disp.revocado else None
        disp.save(update_fields=["revocado", "revocado_en", "revocado_por"])

        try:
            log_user_action(
                user=request.user,
                action="REVOCAR_DISPOSITIVO_MOVIL" if disp.revocado else "REACTIVAR_DISPOSITIVO_MOVIL",
                details=f"Dispositivo {disp.device_id} de {disp.cobrador} {'revocado' if disp.revocado else 'reactivado'}.",
                request=request,
                category_name="Seguridad",
                metadata={"dispositivo_id": disp.id, "device_id": str(disp.device_id)},
            )
        except Exception:
            pass

        try:
            send_telegram_dispositivo_revocado(disp, request.user)
        except Exception:
            pass

        return Response(DispositivoSerializer(disp).data, status=status.HTTP_200_OK)


class RestablecerPinDispositivoAPIView(APIView):
    """
    POST /api/movil/dispositivos/<pk>/restablecer-pin/
    Limpia el verificador PBKDF2 del dispositivo y fuerza creación de un nuevo PIN en el próximo login.
    """

    permission_classes = [EsSupervisorMovilPermission]

    def post(self, request, pk):
        disp = get_object_or_404(Dispositivo.objects.select_related("cobrador"), pk=pk)
        disp.pin_salt = ""
        disp.pin_hash = ""
        disp.pin_configurado_en = None
        disp.requiere_cambio_pin = True
        disp.save(update_fields=["pin_salt", "pin_hash", "pin_configurado_en", "requiere_cambio_pin"])

        try:
            log_user_action(
                user=request.user,
                action="RESTABLECER_PIN_MOVIL",
                details=f"PIN restablecido para {disp.cobrador} en dispositivo {disp.device_id}.",
                request=request,
                category_name="Seguridad",
                metadata={"dispositivo_id": disp.id, "device_id": str(disp.device_id)},
            )
        except Exception:
            pass

        return Response(DispositivoSerializer(disp).data, status=status.HTTP_200_OK)
