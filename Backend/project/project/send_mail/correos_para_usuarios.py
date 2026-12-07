from django.core.mail import send_mail

from django.core.mail import EmailMultiAlternatives

from django.template.loader import get_template

from django.conf import settings

from apps.users.models import User

from project.settings import SERVIDOR

# CONSULTAS
from django.db.models import Q

# ENVIO DE MENSAJE DE EMAIL PARA CODIGO DE VERIFICACION

import logging
from django.template import TemplateDoesNotExist
from apps.actividades.utils import log_user_action, log_system_event

import traceback


def send_email_code_verification(user, code, usuario, accion):
    user_mail = user.email

    # 1. Validar que el usuario tenga un correo configurado
    if not user_mail:
        
        log_system_event(
            message=f"No se pudo enviar correo: El usuario {usuario} no tiene un email configurado.",
            level_name="WARNING",
            source="send_email_code_verification",
            category_name="Correo"
        )
        return 

    # 2. Renderizar la plantilla
    try:
        template = get_template("email/send_code.html")
        context = {"user": usuario, "code": code, "accion": accion}
        content = template.render(context)
    except TemplateDoesNotExist:
        
        log_system_event(
            message=f"No se pudo enviar correo: La plantilla 'email/send_code.html' no existe.",
            level_name="ERROR", 
            source="send_email_code_verification",
            category_name="Correo"
        )
        return 
    except Exception as e:
        log_system_event(
            message=f"Error al renderizar la plantilla de correo: {e}",
            level_name="ERROR",
            source="send_email_code_verification",
            category_name="Correo"
        )
        return 

    # 3. Construir y enviar el correo
    try:
        email = EmailMultiAlternatives(
            subject=f"CÓDIGO DE VERIFICACIÓN: {code}",
            body=f"Su código de verificación es: {code}",  # Texto alternativo si el cliente no soporta HTML
            from_email=settings.EMAIL_HOST_USER,
            to=[user_mail],  # Pasamos la variable directamente como lista
        )
        email.attach_alternative(content, "text/html")

        # fail_silently= fuerza a que lance excepción si falla el SMTP
        email.send(fail_silently=False)

        log_system_event(
                    message=f"Correo de verificación enviado exitosamente a {user_mail} para el usuario {usuario}.",
                    level_name="INFO",
                    source="send_email_code_verification",
                    category_name="Email",
                    metadata={
                        "destinatario": user_mail,
                        "usuario": str(usuario),
                        "accion": accion,
                    },
                )
        return 

    except Exception as e:
        # Captura cualquier error de SMTP, credenciales o caída de red
        log_system_event(
            message=f"Error al enviar correo de verificación a {user_mail}: {e}",
            level_name="ERROR",
            source="send_email_code_verification",
            category_name="Correo"
        )
        return 

# MENSAJES DE ALERTAS PARA LOS ADMINISTRADORES



def send_email_user_conect_or_disconect(usuario, hora, estado):
    # 1. Obtener los correos electrónicos de los destinatarios (evitando valores nulos/vacíos)
    try:
        usuarios_email = list(
            User.objects.filter(Q(rol__role_name="Programador"), status=True)
            .exclude(email__isnull=True)
            .exclude(email__exact="")
            .values_list("email", flat=True)
        )
    except Exception as e:
        log_system_event(
            message=f"Error al obtener los correos de los programadores: {e}",
            level_name="ERROR",
            source="send_email_user_conect_or_disconect",
            category_name="Email",
            traceback=traceback.format_exc(),
            metadata={"usuario_id": getattr(usuario, "id", None)},
        )
        return

    # Si no hay destinatarios o si la bandera SERVIDOR es False, se cancela el envío
    if not SERVIDOR or not usuarios_email:
        if not usuarios_email:
            log_system_event(
                message=f"No se enviará correo para '{usuario}': No hay destinatarios con el rol 'Programador' activos o con correo configurado.",
                level_name="WARNING",
                source="send_email_user_conect_or_disconect",
                category_name="Email",
            )
        return

    # 2. Intentar renderizar la plantilla HTML
    try:
        template = get_template("email/user_conect.html")
        context = {
            "user": usuario,
            "hora": hora,
            "estado": estado,
        }
        content = template.render(context)
    except TemplateDoesNotExist:
        log_system_event(
            message="No se encontró la plantilla 'email/user_conect.html'.",
            level_name="ERROR",
            source="send_email_user_conect_or_disconect",
            category_name="Email",
        )
        return
    except Exception as e:
        log_system_event(
            message=f"Error al renderizar la plantilla para el correo de estado de conexión: {e}",
            level_name="ERROR",
            source="send_email_user_conect_or_disconect",
            category_name="Email",
            traceback=traceback.format_exc(),
        )
        return

    # 3. Intentar construir y enviar el correo electrónico
    try:
        email = EmailMultiAlternatives(
            subject=f"USUARIO HA {estado}",
            body=f"El usuario {usuario} ha cambiado su estado a: {estado} a las {hora}.",
            from_email=settings.EMAIL_HOST_USER,
            to=usuarios_email,
        )
        email.attach_alternative(content, "text/html")
        email.send(fail_silently=False)

        # Log informativo opcional para confirmar el éxito del envío en la bitácora
        log_system_event(
            message=f"Correo de notificación '{estado}' enviado exitosamente para el usuario {usuario}.",
            level_name="INFO",
            source="send_email_user_conect_or_disconect",
            category_name="Email",
            metadata={
                "destinatarios": usuarios_email,
                "estado": estado,
                "usuario": str(usuario),
            },
        )

    except Exception as e:
        # Captura cualquier falla SMTP, de credenciales o de red y guarda la trazabilidad completa
        log_system_event(
            message=f"Error al enviar el correo de notificación de estado para {usuario}: {e}",
            level_name="ERROR",
            source="send_email_user_conect_or_disconect",
            category_name="Email",
            traceback=traceback.format_exc(),
            metadata={"destinatarios": usuarios_email, "estado": estado},
        )
        return


def send_email_code_verification_admins(code, usuario, accion, sucursal=None):
    """
    Envía un código de verificación a todos los usuarios activos con rol
    'Administrador' o 'Programador' (por correo electrónico y notificación interna).
    """
    from apps.actividades.models import Notification

    roles_objetivo = ["Administrador", "Programador"]
    destinatarios_qs = (
        User.objects.filter(
            status=True,
            rol__role_name__in=roles_objetivo,
        )
        .select_related("rol")
        .distinct()
    )

    destinatarios = list(destinatarios_qs)
    if not destinatarios:
        log_system_event(
            message="No hay usuarios activos con rol Administrador o Programador para enviar el código de autorización.",
            level_name="WARNING",
            source="send_email_code_verification_admins",
            category_name="Correo",
            metadata={"usuario": str(usuario), "accion": accion},
        )
        return {
            "ok": False,
            "email_sent": False,
            "email_count": 0,
            "notification_count": 0,
            "recipients_count": 0,
            "error": "No se encontraron usuarios activos con rol Administrador o Programador.",
        }

    nombre_solicitante = usuario.get_full_name() if hasattr(usuario, "get_full_name") else str(usuario)
    sucursal_nombre = getattr(sucursal, "nombre", "") or ""
    sufijo_sucursal = f" (Sucursal: {sucursal_nombre})" if sucursal_nombre else ""

    # 1. Notificación interna del sistema estrictamente a Administradores / Programadores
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

    # 2. Envío de correo electrónico con la plantilla email/send_code.html
    emails = sorted(
        {
            u.email.strip()
            for u in destinatarios
            if getattr(u, "email", None) and u.email.strip()
        }
    )

    email_sent = False
    email_error = None

    if SERVIDOR and emails:
        try:
            template = get_template("email/send_code.html")
            context = {
                "user": f"{nombre_solicitante}{sufijo_sucursal}",
                "code": code,
                "accion": accion,
            }
            content = template.render(context)

            email = EmailMultiAlternatives(
                subject=f"CÓDIGO DE AUTORIZACIÓN ({code}) - {nombre_solicitante}",
                body=(
                    f"El usuario {nombre_solicitante}{sufijo_sucursal} ha solicitado un código "
                    f"de autorización para {accion}.\n\nCódigo de verificación: {code}"
                ),
                from_email=settings.EMAIL_HOST_USER,
                to=emails,
            )
            email.attach_alternative(content, "text/html")
            email.send(fail_silently=False)
            email_sent = True

            log_system_event(
                message=(
                    f"Código de autorización enviado por correo a {len(emails)} "
                    f"administradores/programadores para {nombre_solicitante}."
                ),
                level_name="INFO",
                source="send_email_code_verification_admins",
                category_name="Email",
                metadata={
                    "destinatarios": emails,
                    "usuario": nombre_solicitante,
                    "accion": accion,
                },
            )
        except TemplateDoesNotExist:
            email_error = "La plantilla 'email/send_code.html' no existe."
            log_system_event(
                message=email_error,
                level_name="ERROR",
                source="send_email_code_verification_admins",
                category_name="Correo",
            )
        except Exception as exc:
            email_error = str(exc)
            log_system_event(
                message=f"Error al enviar correo de código de autorización a administradores/programadores: {exc}",
                level_name="ERROR",
                source="send_email_code_verification_admins",
                category_name="Correo",
                traceback=traceback.format_exc(),
                metadata={"destinatarios": emails, "usuario": nombre_solicitante},
            )
    elif not emails:
        email_error = "Los administradores/programadores activos no tienen correo configurado."

    return {
        "ok": email_sent or notification_count > 0,
        "email_sent": email_sent,
        "email_count": len(emails) if email_sent else 0,
        "notification_count": notification_count,
        "recipients_count": len(destinatarios),
        "error": email_error,
    }


