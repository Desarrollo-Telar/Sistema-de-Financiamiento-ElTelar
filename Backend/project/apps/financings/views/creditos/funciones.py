from project.telegram_bot import send_telegram_code_verification


def generar_codigo_seguridad(usuario_regis, accion):
    num = "2026"
    send_telegram_code_verification(
        code=num,
        usuario=usuario_regis,
        accion=accion,
    )
    return num
