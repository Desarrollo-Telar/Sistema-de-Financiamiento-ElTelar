import traceback

from apps.actividades.utils import log_system_event
from apps.users.models import User
from project.telegram_bot import (
    send_telegram_code_verification,
    send_telegram_user_session,
)


def send_email_code_verification(user, code, usuario=None, accion="Verificación de seguridad"):
    """
    Envía el código de verificación por medio del bot de Telegram en lugar de correo electrónico.
    Mantiene la firma compatible con las llamadas existentes del sistema.
    """
    solicitante = usuario if usuario is not None else user
    try:
        return send_telegram_code_verification(
            code=code,
            usuario=solicitante,
            accion=accion,
            user=user,
        )
    except Exception as e:
        log_system_event(
            message=f"Error al enviar código de verificación por Telegram para {solicitante}: {e}",
            level_name="ERROR",
            source="send_email_code_verification",
            category_name="Telegram",
            traceback=traceback.format_exc(),
        )
        return {"ok": False, "error": str(e)}


def send_email_user_conect_or_disconect(usuario, hora, estado):
    """
    Notifica vía bot de Telegram cuando un usuario ingresa, sale o cierra sesión automáticamente.
    """
    try:
        return send_telegram_user_session(usuario=usuario, hora=hora, estado=estado)
    except Exception as e:
        log_system_event(
            message=f"Error al enviar notificación de sesión por Telegram para {usuario}: {e}",
            level_name="ERROR",
            source="send_email_user_conect_or_disconect",
            category_name="Telegram",
            traceback=traceback.format_exc(),
            metadata={"usuario_id": getattr(usuario, "id", None), "estado": estado},
        )
        return {"ok": False, "error": str(e)}


def send_email_code_verification_admins(code, usuario, accion, sucursal=None):
    """
    Envía un código de verificación a los Administradores y Programadores mediante
    el bot de Telegram y notificación interna del sistema.
    """
    from apps.actividades.models import Notification

    roles_objetivo = ["Administrador", "Programador"]
    destinatarios = list(
        User.objects.filter(
            status=True,
            rol__role_name__in=roles_objetivo,
        )
        .select_related("rol")
        .distinct()
    )

    nombre_solicitante = (
        usuario.get_full_name() if hasattr(usuario, "get_full_name") else str(usuario)
    )
    sucursal_nombre = getattr(sucursal, "nombre", "") or ""
    sufijo_sucursal = f" (Sucursal: {sucursal_nombre})" if sucursal_nombre else ""

    # 1. Notificación interna estrictamente a Administradores / Programadores
    notification_count = 0
    for admin_user in destinatarios:
        try:
            Notification.objects.create(
                user=admin_user,
                title=f"Código de Autorización: {code}",
                message=(
                    f"El asesor {nombre_solicitante}{sufijo_sucursal} solicitó un código "
                    f"de verificación para {accion}. Código: {code}"
                ),
                especificaciones={
                    "tipo": "codigo_autorizacion_cliente",
                    "codigo": str(code),
                    "solicitante_id": getattr(usuario, "id", None),
                    "solicitante": nombre_solicitante,
                    "accion": accion,
                    "sucursal": sucursal_nombre,
                },
            )
            notification_count += 1
        except Exception as exc:
            log_system_event(
                message=f"No se pudo crear notificación interna de código para {admin_user}: {exc}",
                level_name="WARNING",
                source="send_email_code_verification_admins",
                category_name="Notificacion",
            )

    # 2. Envío del código al bot de Telegram (en vez de correo electrónico)
    res_telegram = send_telegram_code_verification(
        code=code,
        usuario=usuario,
        accion=accion,
        sucursal=sucursal,
    )
    telegram_sent = bool(res_telegram.get("ok"))
    telegram_error = None
    if not telegram_sent:
        errores = res_telegram.get("errors")
        telegram_error = (
            " | ".join(errores)
            if isinstance(errores, list) and errores
            else res_telegram.get("error")
        )

    return {
        "ok": telegram_sent or notification_count > 0,
        "telegram_sent": telegram_sent,
        "telegram_count": res_telegram.get("sent_count", 0),
        "email_sent": False,
        "email_count": 0,
        "notification_count": notification_count,
        "recipients_count": max(len(destinatarios), res_telegram.get("sent_count", 0)),
        "error": telegram_error,
    }
