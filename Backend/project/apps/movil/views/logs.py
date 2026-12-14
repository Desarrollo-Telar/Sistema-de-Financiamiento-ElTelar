from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

from apps.actividades.models import LogCategory, LogLevel, SystemLog
from apps.actividades.utils import log_system_event
from apps.movil.models import Dispositivo
from apps.movil.permissions import ROLES_SUPERVISOR_MOVIL
from apps.movil.serializers import LogFalloMovilInputSerializer

MAX_LOGS_POR_LOTE = 50
MAX_ALERTAS_TELEGRAM_POR_LOTE = 3
CLAVES_SENSIBLES = {
    "password",
    "pass",
    "pwd",
    "pin",
    "pin_hash",
    "pin_salt",
    "token",
    "access",
    "refresh",
    "authorization",
    "secret",
    "api_key",
}


def _sanitizar_dict(data):
    """Elimina recursivamente claves sensibles para evitar exponer credenciales o tokens en logs."""
    if isinstance(data, dict):
        limpio = {}
        for k, v in data.items():
            if str(k).strip().lower() in CLAVES_SENSIBLES:
                limpio[k] = "***REDACTED***"
            else:
                limpio[k] = _sanitizar_dict(v)
        return limpio
    if isinstance(data, list):
        return [_sanitizar_dict(item) for item in data[:50]]
    if isinstance(data, str) and len(data) > 2000:
        return data[:2000] + "... [truncado]"
    return data


def _obtener_ip_cliente(request) -> str | None:
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


class OptionalJWTAuthentication(JWTAuthentication):
    """
    Autentica con JWT si el token es válido; si el token está expirado o es inválido,
    no bloquea el reporte de fallo (devuelve None y marca `request.jwt_fallo_auth = True`)
    para poder capturar crashes ocurridos antes del login o tras expirar la sesión.
    """

    def authenticate(self, request):
        try:
            return super().authenticate(request)
        except (InvalidToken, TokenError, AuthenticationFailed):
            request.jwt_fallo_auth = True
            return None


def _guardar_log_sin_telegram(
    *,
    message: str,
    level_name: str,
    source: str,
    category_name: str,
    traceback_text: str | None,
    metadata: dict,
) -> SystemLog:
    level, _ = LogLevel.objects.get_or_create(
        name=level_name.upper(),
        defaults={
            "description": f"Nivel {level_name}",
            "priority": {
                "DEBUG": 10,
                "INFO": 20,
                "WARNING": 30,
                "ERROR": 40,
                "CRITICAL": 50,
            }.get(level_name.upper(), 40),
        },
    )
    category, _ = LogCategory.objects.get_or_create(
        name=category_name,
        defaults={"description": f"Eventos de {category_name}"},
    )
    return SystemLog.objects.create(
        level=level,
        source=source,
        message=message,
        category=category,
        traceback=traceback_text,
        metadata=metadata,
    )


class RegistrarLogMovilAPIView(APIView):
    """
    POST /api/movil/logs/
    Registra fallos, excepciones o eventos de diagnóstico enviados desde la app Flutter.
    - Acepta un log individual o un lote offline `{"logs": [...]}` (hasta 50 por petición).
    - Funciona autenticado (asocia usuario y dispositivo) y también sin sesión/token expirado
      (para capturar crashes de arranque o login).
    - Guarda en `SystemLog` (categoría "App Móvil") y notifica automáticamente a
      `TELAR - PROGRAMADORES` en Telegram para niveles `ERROR` y `CRITICAL`.

    GET /api/movil/logs/
    Permite a Administradores/Programadores consultar los logs recientes de la app móvil.
    """

    authentication_classes = [OptionalJWTAuthentication, SessionAuthentication]
    permission_classes = [AllowAny]
    throttle_scope = "movil_sync"

    def post(self, request):
        raw = request.data
        if isinstance(raw, dict) and "logs" in raw:
            items = raw.get("logs")
            if not isinstance(items, list) or not items:
                return Response(
                    {"code": "logs_vacios", "detail": "El campo 'logs' debe ser una lista no vacía."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if len(items) > MAX_LOGS_POR_LOTE:
                return Response(
                    {
                        "code": "lote_excedido",
                        "detail": f"Máximo {MAX_LOGS_POR_LOTE} logs por petición.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
        elif isinstance(raw, list):
            if not raw or len(raw) > MAX_LOGS_POR_LOTE:
                return Response(
                    {
                        "code": "lote_invalido",
                        "detail": f"Debe enviar entre 1 y {MAX_LOGS_POR_LOTE} logs.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            items = raw
        else:
            items = [raw]

        serializer = LogFalloMovilInputSerializer(data=items, many=True)
        serializer.is_valid(raise_exception=True)

        user = request.user if getattr(request.user, "is_authenticated", False) else None
        header_device_id = (request.headers.get("X-Device-Id") or "").strip()
        ip_cliente = _obtener_ip_cliente(request)
        user_agent = (request.META.get("HTTP_USER_AGENT") or "")[:250]

        dispositivo_info = None
        if user is not None and header_device_id:
            try:
                disp = Dispositivo.objects.filter(cobrador=user, device_id=header_device_id).first()
                if disp is not None:
                    dispositivo_info = {
                        "id": disp.id,
                        "device_id": str(disp.device_id),
                        "nombre": disp.nombre,
                    }
            except Exception:
                dispositivo_info = None

        log_ids = []
        alertas_enviadas = 0

        for item in serializer.validated_data:
            nivel = item["level"]
            origen_base = (item.get("source") or "AppMovil").strip()
            pantalla = item["screen_final"]
            source_final = f"AppMovil · {origen_base}"
            if pantalla and pantalla.lower() not in source_final.lower():
                source_final = f"{source_final} ({pantalla})"
            source_final = source_final[:100]

            categoria = (item.get("category") or "App Móvil").strip()[:50] or "App Móvil"

            meta = {
                "origen": "app_movil",
                "usuario": (
                    {
                        "id": user.id,
                        "username": user.username,
                        "nombre": user.get_full_name(),
                        "rol": getattr(getattr(user, "rol", None), "role_name", None),
                        "sucursal": getattr(getattr(user, "sucursal", None), "nombre", None),
                    }
                    if user is not None
                    else None
                ),
                "jwt_expirado_o_invalido": bool(getattr(request, "jwt_fallo_auth", False)),
                "dispositivo": dispositivo_info,
                "device_id": item.get("device_id") or header_device_id or None,
                "device_model": item.get("device_model") or None,
                "os_version": item.get("os_version") or None,
                "app_version": item.get("app_version") or None,
                "screen": pantalla or None,
                "error_type": item.get("error_type") or None,
                "offline": item.get("offline"),
                "occurred_at": item["occurred_at"].isoformat() if item.get("occurred_at") else None,
                "ip_address": ip_cliente,
                "user_agent": user_agent or None,
                "context": _sanitizar_dict(item["context_final"]),
            }

            es_error = nivel in ("ERROR", "CRITICAL")
            if es_error and alertas_enviadas < MAX_ALERTAS_TELEGRAM_POR_LOTE:
                entry = log_system_event(
                    message=item["message"],
                    level_name=nivel,
                    source=source_final,
                    category_name=categoria,
                    traceback=item["traceback_final"],
                    metadata=meta,
                )
                alertas_enviadas += 1
            elif es_error:
                # En lotes grandes guardamos todos los logs en BD sin inundar Telegram
                entry = _guardar_log_sin_telegram(
                    message=item["message"],
                    level_name=nivel,
                    source=source_final,
                    category_name=categoria,
                    traceback_text=item["traceback_final"],
                    metadata=meta,
                )
            else:
                entry = log_system_event(
                    message=item["message"],
                    level_name=nivel,
                    source=source_final,
                    category_name=categoria,
                    traceback=item["traceback_final"],
                    metadata=meta,
                )

            log_ids.append(entry.id)

        return Response(
            {
                "registrados": len(log_ids),
                "log_ids": log_ids,
                "server_time": timezone.localtime(timezone.now()).isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )

    def get(self, request):
        user = request.user if getattr(request.user, "is_authenticated", False) else None
        role_name = getattr(getattr(user, "rol", None), "role_name", None) if user else None
        if user is None or (not getattr(user, "is_superuser", False) and role_name not in ROLES_SUPERVISOR_MOVIL):
            return Response(
                {"code": "sin_permiso", "detail": "Solo personal autorizado puede consultar los logs móviles."},
                status=status.HTTP_403_FORBIDDEN,
            )

        qs = SystemLog.objects.select_related("level", "category").filter(
            Q(category__name="App Móvil") | Q(source__startswith="AppMovil")
        )

        level = (request.query_params.get("level") or "").strip().upper()
        if level:
            qs = qs.filter(level__name=level)

        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(message__icontains=q) | Q(source__icontains=q) | Q(traceback__icontains=q))

        try:
            limit = max(1, min(int(request.query_params.get("limit", 50)), 200))
        except ValueError:
            limit = 50

        logs = [
            {
                "id": entry.id,
                "timestamp": timezone.localtime(entry.timestamp).isoformat(),
                "level": entry.level.name if entry.level_id else "INFO",
                "source": entry.source,
                "category": entry.category.name if entry.category_id else None,
                "message": entry.message,
                "traceback": entry.traceback,
                "metadata": entry.metadata,
            }
            for entry in qs[:limit]
        ]

        return Response(
            {
                "total": len(logs),
                "logs": logs,
            },
            status=status.HTTP_200_OK,
        )
