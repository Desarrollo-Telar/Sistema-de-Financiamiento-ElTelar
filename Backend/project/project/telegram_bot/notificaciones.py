from datetime import datetime, date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.actividades.utils import log_system_event
from project.settings import SERVIDOR
from .client import TelegramBotClient, esc, get_chat_ids_for_scope


def _formatear_fecha_hora(valor) -> str:
    if not valor:
        valor = timezone.localtime(timezone.now())
    if isinstance(valor, datetime):
        if timezone.is_aware(valor):
            valor = timezone.localtime(valor)
        return valor.strftime("%d/%m/%Y %H:%M:%S")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    return str(valor)


def _formatear_fecha(valor) -> str:
    if not valor:
        return "N/A"
    if isinstance(valor, datetime):
        if timezone.is_aware(valor):
            valor = timezone.localtime(valor)
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    return str(valor)


def _formatear_monto(valor) -> str:
    try:
        num = Decimal(str(valor or 0))
        return f"Q {num:,.2f}"
    except Exception:
        return f"Q {valor or '0.00'}"


def _etiqueta_cuota(cuota) -> str:
    """Construye una descripción compacta de la entidad dueña de la cuota (Crédito / Acreedor / Seguro)."""
    credito = getattr(cuota, "credit_id", None)
    if credito is not None:
        codigo = getattr(credito, "codigo_credito", None) or f"ID {credito.id}"
        cliente = getattr(credito, "customer_id", None)
        nombre_cliente = cliente.get_full_name() if hasattr(cliente, "get_full_name") else str(cliente or "")
        return f"Crédito <b>{esc(codigo)}</b> · {esc(nombre_cliente)}"

    acreedor = getattr(cuota, "acreedor", None)
    if acreedor is not None:
        return f"Acreedor <b>{esc(acreedor)}</b>"

    seguro = getattr(cuota, "seguro", None)
    if seguro is not None:
        return f"Seguro <b>{esc(seguro)}</b>"

    return f"Plan #{getattr(cuota, 'id', 'N/A')}"


# =========================================================================
# 1. ENVÍO DE CÓDIGOS DE VERIFICACIÓN / AUTORIZACIÓN
# =========================================================================
def send_telegram_code_verification(
    code,
    usuario,
    accion: str = "Verificación de seguridad",
    user=None,
    sucursal=None,
) -> dict:
    """
    Envía un código de verificación/autorización vía Telegram a los Administradores / Programadores
    (y al usuario destinatario específico si tiene `telegram_chat_id`).
    """
    nombre_solicitante = (
        usuario.get_full_name() if hasattr(usuario, "get_full_name") else str(usuario or "Usuario")
    )
    rol_obj = getattr(usuario, "rol", None)
    rol_nombre = getattr(rol_obj, "role_name", "") or ""
    sucursal_nombre = getattr(sucursal, "nombre", "") or getattr(getattr(usuario, "sucursal", None), "nombre", "") or ""
    ahora_str = _formatear_fecha_hora(timezone.now())

    lineas = [
        "🔐 <b>CÓDIGO DE VERIFICACIÓN · EL TELAR</b>",
        "",
        f"👤 <b>Solicitante:</b> {esc(nombre_solicitante)}" + (f" ({esc(rol_nombre)})" if rol_nombre else ""),
    ]
    if sucursal_nombre:
        lineas.append(f"🏢 <b>Sucursal:</b> {esc(sucursal_nombre)}")
    lineas.extend([
        f"📌 <b>Acción:</b> {esc(accion)}",
        f"🕒 <b>Fecha/Hora:</b> {esc(ahora_str)}",
        "",
        f"🔑 <b>Código:</b> <code>{esc(code)}</code>",
        "",
        "<i>Toque el código para copiarlo. Uso confidencial.</i>",
    ])
    mensaje = "\n".join(lineas)

    users_list = [user] if user is not None else None
    chat_ids = get_chat_ids_for_scope("admins", users=users_list)

    client = TelegramBotClient()
    resultado = client.send_to_many(chat_ids, mensaje, parse_mode="HTML")

    if resultado.get("ok"):
        log_system_event(
            message=f"Código de verificación enviado por Telegram para {nombre_solicitante} ({accion}).",
            level_name="INFO",
            source="send_telegram_code_verification",
            category_name="Telegram",
            metadata={
                "usuario": nombre_solicitante,
                "accion": accion,
                "chat_ids_count": resultado.get("sent_count", 0),
            },
        )
    return resultado


# =========================================================================
# 2. INGRESO Y SALIDA DE USUARIOS DEL SISTEMA
# =========================================================================
def send_telegram_user_session(usuario, hora, estado: str) -> dict:
    """Notifica vía Telegram cuando un usuario ingresa o sale del sistema."""
    if not SERVIDOR:
        return {"ok": False, "error": "SERVIDOR=False"}

    estado_upper = str(estado or "").upper()
    if "INGRES" in estado_upper:
        icono = "🟢"
        titulo = "INGRESO AL SISTEMA"
    elif "AUTOMAT" in estado_upper:
        icono = "🟠"
        titulo = "CIERRE AUTOMÁTICO POR INACTIVIDAD"
    else:
        icono = "🔴"
        titulo = "SALIDA DEL SISTEMA"

    nombre = usuario.get_full_name() if hasattr(usuario, "get_full_name") else str(usuario)
    username = getattr(usuario, "username", "") or ""
    rol = getattr(getattr(usuario, "rol", None), "role_name", "") or "Sin rol"
    sucursal = getattr(getattr(usuario, "sucursal", None), "nombre", "") or "Sin sucursal"
    fecha_hora = _formatear_fecha_hora(hora)

    lineas = [
        f"{icono} <b>{titulo}</b>",
        "",
        f"👤 <b>Usuario:</b> {esc(nombre)}" + (f" (<code>{esc(username)}</code>)" if username else ""),
        f"🪪 <b>Rol:</b> {esc(rol)}",
        f"🏢 <b>Sucursal:</b> {esc(sucursal)}",
        f"📌 <b>Evento:</b> {esc(estado)}",
        f"🕒 <b>Fecha/Hora:</b> {esc(fecha_hora)}",
    ]
    mensaje = "\n".join(lineas)

    chat_ids = get_chat_ids_for_scope("programador")
    client = TelegramBotClient()
    resultado = client.send_to_many(chat_ids, mensaje, parse_mode="HTML")

    if resultado.get("ok"):
        log_system_event(
            message=f"Notificación de sesión '{estado}' enviada por Telegram para {nombre}.",
            level_name="INFO",
            source="send_telegram_user_session",
            category_name="Telegram",
            metadata={"usuario": nombre, "estado": estado, "sent_count": resultado.get("sent_count", 0)},
        )
    return resultado


# =========================================================================
# 3. RECORDATORIO DIARIO DE COBRANZA
# =========================================================================
def send_telegram_recordatorio_cobranza(cobranza, detalle_informe=None) -> dict:
    """Envía recordatorio diario de gestión de cobranza vía Telegram."""
    if not SERVIDOR:
        return {"ok": False, "error": "SERVIDOR=False"}

    credito = getattr(cobranza, "credito", None)
    codigo_credito = getattr(credito, "codigo_credito", None) or str(credito or "N/A")
    cliente = getattr(credito, "customer_id", None) if credito else None
    nombre_cliente = cliente.get_full_name() if hasattr(cliente, "get_full_name") else str(cliente or "N/A")
    asesor = getattr(cobranza, "asesor_credito", None)
    asesor_usuario = getattr(asesor, "usuario", None) if asesor else None

    cuota = getattr(cobranza, "cuota", None)
    mes_cuota = getattr(cuota, "mes", None)
    fecha_promesa = _formatear_fecha(getattr(cobranza, "fecha_promesa_pago", None))
    fecha_limite = _formatear_fecha(getattr(cobranza, "fecha_limite_cuota", None))
    estado_cob = getattr(cobranza, "estado_cobranza", "") or "PENDIENTE"
    resultado_cob = getattr(cobranza, "resultado", "") or "Sin resultado"
    telefono = getattr(cobranza, "telefono_contacto", "") or "N/A"
    monto_pend = _formatear_monto(getattr(cobranza, "monto_pendiente", 0))
    interes_pend = _formatear_monto(getattr(cobranza, "interes_pendiente", 0))
    mora_pend = _formatear_monto(getattr(cobranza, "mora_pendiente", 0))
    observaciones = (getattr(cobranza, "observaciones", "") or "").strip()

    lineas = [
        "📢 <b>RECORDATORIO DE COBRANZA</b>",
        "",
        f"💳 <b>Crédito:</b> {esc(codigo_credito)}",
        f"👤 <b>Cliente:</b> {esc(nombre_cliente)}",
        f"📞 <b>Teléfono:</b> {esc(telefono)}",
    ]
    if asesor:
        lineas.append(f"🧑‍💼 <b>Asesor:</b> {esc(asesor)}")
    if mes_cuota is not None:
        lineas.append(f"🔢 <b>Cuota No.:</b> {esc(mes_cuota)}")

    lineas.extend([
        f"📅 <b>Promesa de pago:</b> {esc(fecha_promesa)}",
        f"⏳ <b>Fecha límite cuota:</b> {esc(fecha_limite)}",
        f"📌 <b>Estado:</b> {esc(estado_cob)} · {esc(resultado_cob)}",
        f"💰 <b>Saldo pendiente:</b> {esc(monto_pend)} (Int: {esc(interes_pend)} · Mora: {esc(mora_pend)})",
    ])

    if observaciones:
        lineas.append(f"📝 <b>Observaciones:</b> {esc(observaciones[:350])}")

    if detalle_informe is not None:
        resumen_inf = getattr(detalle_informe, "descripcion", None) or getattr(detalle_informe, "observaciones", None)
        if resumen_inf:
            lineas.append(f"📄 <b>Informe:</b> {esc(str(resumen_inf)[:250])}")

    lineas.append("")
    lineas.append('🔗 <a href="https://www.ii-eltelarsa.com">Abrir plataforma El Telar</a>')
    mensaje = "\n".join(lineas)

    users_list = [asesor_usuario] if asesor_usuario is not None else None
    chat_ids = get_chat_ids_for_scope("cobranza", users=users_list)
    client = TelegramBotClient()
    resultado = client.send_to_many(chat_ids, mensaje, parse_mode="HTML")

    if resultado.get("ok"):
        log_system_event(
            message=f"Recordatorio de cobranza enviado por Telegram para el crédito {codigo_credito}.",
            level_name="INFO",
            source="send_telegram_recordatorio_cobranza",
            category_name="Telegram",
            metadata={
                "cobranza_id": getattr(cobranza, "id", None),
                "credito": str(codigo_credito),
                "sent_count": resultado.get("sent_count", 0),
            },
        )
    return resultado


# =========================================================================
# 4. RECORDATORIOS DIARIOS DE CUOTAS
# =========================================================================
def _construir_reporte_cuotas(titulo: str, subtitulo: str, cuotas, mostrar_limite: bool = False) -> str:
    lista_cuotas = list(cuotas) if cuotas is not None else []
    total = len(lista_cuotas)

    lineas = [
        titulo,
        subtitulo,
        f"📊 <b>Total de cuotas:</b> {total}",
        "",
    ]

    for idx, cuota in enumerate(lista_cuotas, start=1):
        etiqueta = _etiqueta_cuota(cuota)
        mes = getattr(cuota, "mes", "N/A")
        vencimiento = _formatear_fecha(getattr(cuota, "due_date", None))
        limite = _formatear_fecha(getattr(cuota, "fecha_limite", None))
        monto_cuota = _formatear_monto(getattr(cuota, "installment", 0))
        mora = _formatear_monto(getattr(cuota, "mora", 0))

        detalle_fecha = f"Límite: {esc(limite)}" if mostrar_limite else f"Vence: {esc(vencimiento)}"
        lineas.append(
            f"{idx}. {etiqueta}\n"
            f"   • Cuota #{esc(mes)} · {detalle_fecha} · Cuota: {esc(monto_cuota)} · Mora: {esc(mora)}"
        )

    lineas.append("")
    lineas.append('🔗 <a href="https://www.ii-eltelarsa.com">Ver detalle en plataforma El Telar</a>')
    return "\n".join(lineas)


def send_telegram_cuotas_vencimiento(cuotas, dia=None) -> dict:
    """Envía reporte diario de cuotas cuya fecha de vencimiento es hoy."""
    if not SERVIDOR:
        return {"ok": False, "error": "SERVIDOR=False"}

    hoy = timezone.localtime(timezone.now()).date() if dia is None else dia
    hasta = hoy + timedelta(days=16)

    mensaje = _construir_reporte_cuotas(
        titulo="📅 <b>CUOTAS EN FECHA DE VENCIMIENTO HOY</b>",
        subtitulo=f"🗓️ Fecha: <b>{esc(_formatear_fecha(hoy))}</b> (próxima actualización: {esc(_formatear_fecha(hasta))})",
        cuotas=cuotas,
        mostrar_limite=False,
    )

    chat_ids = get_chat_ids_for_scope("programador")
    client = TelegramBotClient()
    resultado = client.send_to_many(chat_ids, mensaje, parse_mode="HTML")

    if resultado.get("ok"):
        log_system_event(
            message=f"Reporte de cuotas en fecha de vencimiento enviado por Telegram ({hoy}).",
            level_name="INFO",
            source="send_telegram_cuotas_vencimiento",
            category_name="Telegram",
            metadata={"fecha": str(hoy), "sent_count": resultado.get("sent_count", 0)},
        )
    return resultado


def send_telegram_cuotas_fecha_limite(cuotas, dia=None) -> dict:
    """Envía reporte diario de cuotas que alcanzaron su fecha límite hoy."""
    if not SERVIDOR:
        return {"ok": False, "error": "SERVIDOR=False"}

    hoy = timezone.localtime(timezone.now()).date() if dia is None else dia

    mensaje = _construir_reporte_cuotas(
        titulo="⚠️ <b>CUOTAS EN FECHA LÍMITE HOY</b>",
        subtitulo=f"🗓️ Fecha: <b>{esc(_formatear_fecha(hoy))}</b>",
        cuotas=cuotas,
        mostrar_limite=True,
    )

    chat_ids = get_chat_ids_for_scope("programador")
    client = TelegramBotClient()
    resultado = client.send_to_many(chat_ids, mensaje, parse_mode="HTML")

    if resultado.get("ok"):
        log_system_event(
            message=f"Reporte de cuotas en fecha límite enviado por Telegram ({hoy}).",
            level_name="INFO",
            source="send_telegram_cuotas_fecha_limite",
            category_name="Telegram",
            metadata={"fecha": str(hoy), "sent_count": resultado.get("sent_count", 0)},
        )
    return resultado


def send_telegram_cuotas_proximas_vencer(cuotas, hoy, hasta) -> dict:
    """Envía recordatorio de cuotas próximas a vencer en el rango [hoy, hasta]."""
    if not SERVIDOR:
        return {"ok": False, "error": "SERVIDOR=False"}

    lista_cuotas = list(cuotas) if cuotas is not None else []
    if not lista_cuotas:
        return {"ok": True, "sent_count": 0, "skipped": True}

    mensaje = _construir_reporte_cuotas(
        titulo="🔔 <b>CUOTAS PRÓXIMAS A VENCER</b>",
        subtitulo=f"🗓️ Rango: <b>{esc(_formatear_fecha(hoy))}</b> al <b>{esc(_formatear_fecha(hasta))}</b>",
        cuotas=lista_cuotas,
        mostrar_limite=False,
    )

    chat_ids = get_chat_ids_for_scope("programador")
    client = TelegramBotClient()
    resultado = client.send_to_many(chat_ids, mensaje, parse_mode="HTML")

    if resultado.get("ok"):
        log_system_event(
            message=f"Recordatorio de cuotas próximas a vencer ({hoy} a {hasta}) enviado por Telegram.",
            level_name="INFO",
            source="send_telegram_cuotas_proximas_vencer",
            category_name="Telegram",
            metadata={"rango": f"{hoy} - {hasta}", "sent_count": resultado.get("sent_count", 0)},
        )
    return resultado
