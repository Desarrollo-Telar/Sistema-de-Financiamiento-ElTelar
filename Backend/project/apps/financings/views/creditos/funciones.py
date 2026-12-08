from project.send_mail import send_email_code_verification_admins


def generar_codigo_seguridad(usuario_regis, accion):
    num = "2026"
    send_email_code_verification_admins(
        code=num,
        usuario=usuario_regis,
        accion=accion,
    )
    return num
