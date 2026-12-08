import traceback

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template import TemplateDoesNotExist
from django.template.loader import get_template

from apps.actividades.utils import log_system_event
from apps.users.models import User
from project.settings import SERVIDOR
from project.telegram_bot import (
    send_telegram_code_verification,
    send_telegram_user_session,
)


def _enviar_correo_codigo(emails: list[str], code, nombre_solicitante: str, accion: str) -> tuple[bool, str | None]:
    """Envía el código de verificación por correo usando la plantilla `email/send_code.html`."""
    if not SERVIDOR:
        return False, "SERVIDOR=False"
    if not emails:
        return False, "No hay correos configurados para los destinatarios."

    try:
        template = get_template("email/send_code.html")
        content = template.render(
            {
                "user": nombre_solicitante,
                "code": code,
                "accion": accion,
            }
        )
    except TemplateDoesNotExist:
        msg = "La plantilla 'email/send_code.html' no existe."
        log_system_event(
            message=msg,
            level_name="ERROR",
            source="_enviar_correo_codigo",
            category_name="Correo",
        )
        return False, msg
    except Exception as exc:
        log_system_event(
            message=f"Error al renderizar plantilla de código de verificación: {exc}",
            level_name="ERROR",
            source="_enviar_correo_codigo",
            category_name="Correo",
            traceback=traceback.format_exc(),
        )
        return False, str(exc)

    try:
        email = EmailMultiAlternatives(
            subject=f"CÓDIGO DE VERIFICACIÓN: {code}",
            body=(
                f"El usuario {nombre_solicitante} ha solicitado un código de verificación "
                f"para {accion}.\n\nCódigo de verificación: {code}"
            ),
            from_email=settings.EMAIL_HOST_USER,
            to=emails,
        )
        email.attach_alternative(content, "text/html")
        email.send(fail_silently=False)

        log_system_event(
            message=f"Correo de verificación enviado exitosamente a {len(emails)} destinatario(s) para {nombre_solicitante}.",
            level_name="INFO",
            source="_enviar_correo_codigo",
            category_name="Email",
            metadata={
                "destinatarios": emails,
                "usuario": nombre_solicitante,
                "accion": accion,
            },
        )
        return True, None
    except Exception as exc:
        log_system_event(
            message=f"Error al enviar correo de verificación para {nombre_solicitante}: {exc}",
            level_name="ERROR",
            source="_enviar_correo_codigo",
            category_name="Correo",
            traceback=traceback.format_exc(),
            metadata={"destinatarios": emails, "accion": accion},
        )
        return False, str(exc)


def send_email_code_verification(user, code, usuario=None, accion="Verificación de seguridad"):
    """
    Envía el código de verificación tanto por Telegram como por correo electrónico.
    """
    solicitante = usuario if usuario is not None else user
    nombre_solicitante = (
        solicitante.get_full_name() if hasattr(solicitante, "get_full_name") else str(solicitante)
    )

    # 1. Envío por Telegram
    res_telegram = {"ok": False}
    try:
        res_telegram = send_telegram_code_verification(
            code=code,
            usuario=solicitante,
            accion=accion,
            user=user,
        )
    except Exception as e:
        log_system_event(
            message=f"Error al enviar código de verificación por Telegram para {nombre_solicitante}: {e}",
            level_name="ERROR",
            source="send_email_code_verification",
            category_name="Telegram",
            traceback=traceback.format_exc(),
        )

    # 2. Envío por correo electrónico
    user_mail = (getattr(user, "email", None) or "").strip()
    email_sent = False
    email_error = None
    if user_mail:
        email_sent, email_error = _enviar_correo_codigo(
            emails=[user_mail],
            code=code,
            nombre_solicitante=nombre_solicitante,
            accion=accion,
        )
    else:
        log_system_event(
            message=f"No se pudo enviar correo de código: el usuario {user} no tiene email configurado.",
            level_name="WARNING",
            source="send_email_code_verification",
            category_name="Correo",
        )

    return {
        "ok": bool(res_telegram.get("ok")) or email_sent,
        "telegram_sent": bool(res_telegram.get("ok")),
        "email_sent": email_sent,
        "error": email_error if not (res_telegram.get("ok") or email_sent) else None,
    }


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
    Envía un código de verificación a los Administradores y Programadores mediante:
      1. Notificación interna del sistema
      2. Bot de Telegram (grupo de administradores)
      3. Correo electrónico (email/send_code.html)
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
    etiqueta_solicitante = f"{nombre_solicitante}{sufijo_sucursal}"

    # 1. Notificación interna estrictamente a Administradores / Programadores
    notification_count = 0
    for admin_user in destinatarios:
        try:
            Notification.objects.create(
                user=admin_user,
                title=f"Código de Autorización: {code}",
                message=(
                    f"El asesor {etiqueta_solicitante} solicitó un código "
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

    # 2. Envío por Bot de Telegram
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

    # 3. Envío por Correo Electrónico a Administradores y Programadores activos
    emails = sorted(
        {
            u.email.strip()
            for u in destinatarios
            if getattr(u, "email", None) and u.email.strip()
        }
    )
    email_sent, email_error = _enviar_correo_codigo(
        emails=emails,
        code=code,
        nombre_solicitante=etiqueta_solicitante,
        accion=accion,
    )

    errores_combinados = [e for e in (telegram_error, email_error) if e]
    return {
        "ok": telegram_sent or email_sent or notification_count > 0,
        "telegram_sent": telegram_sent,
        "telegram_count": res_telegram.get("sent_count", 0),
        "email_sent": email_sent,
        "email_count": len(emails) if email_sent else 0,
        "notification_count": notification_count,
        "recipients_count": max(len(destinatarios), res_telegram.get("sent_count", 0)),
        "error": " | ".join(errores_combinados) if errores_combinados else None,
    }
