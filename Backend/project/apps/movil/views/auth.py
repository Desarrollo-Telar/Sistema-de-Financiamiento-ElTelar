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
)


def _offline_max_horas() -> int:
    return int(getattr(settings, "OFFLINE_MAX_HORAS", 72))


class LoginMovilAPIView(APIView):
    """
    POST /api/auth/login/
    Inicio de sesión online para la app móvil Flutter.
    Valida credenciales, estado de usuario y registra/valida `Dispositivo`.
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

        disp, created = Dispositivo.objects.get_or_create(
            device_id=device_id,
            defaults={"cobrador": user, "nombre": nombre_equipo},
        )

        if disp.revocado or disp.cobrador_id != user.id:
            return Response(
                {
                    "code": "dispositivo_revocado",
                    "detail": "Este dispositivo está revocado o vinculado a otro usuario.",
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
                "usuario": PerfilMovilSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )


class RefreshMovilAPIView(APIView):
    """
    POST /api/auth/refresh/
    Renueva el token de acceso JWT SIN rotar el refresh token (seguro ante red intermitente)
    y verifica que el usuario siga activo y el dispositivo no esté revocado.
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

        # Verificar que el dispositivo (por header o claim del token) no esté revocado
        validar_dispositivo_header(request, user, exigir_header=False)
        token_device_id = token.get("device_id")
        if token_device_id:
            disp = Dispositivo.objects.filter(device_id=token_device_id).first()
            if disp and (disp.revocado or disp.cobrador_id != user.id):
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
    Devuelve perfil, rol, sucursal, permisos, `server_time` y `offline_max_horas`.
    Sirve también para detectar revocación remota del dispositivo.
    """

    permission_classes = [DispositivoActivoPermission]

    def get(self, request):
        ahora = timezone.localtime(timezone.now())
        return Response(
            {
                "server_time": ahora.isoformat(),
                "offline_max_horas": _offline_max_horas(),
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
        disp = get_object_or_404(Dispositivo, pk=pk)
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

        return Response(DispositivoSerializer(disp).data, status=status.HTTP_200_OK)
