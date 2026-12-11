import json
import threading
from datetime import datetime, date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.actividades.utils import log_system_event
from project.settings import SERVIDOR
from .client import TelegramBotClient, esc, get_chat_ids_for_scope

_error_notify_guard = threading.local()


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


# =========================================================================
# 5. RECIBOS Y/O PAGOS (TELAR - RECIBOS Y/O PAGOS)
# =========================================================================
def send_telegram_recibo(recibo) -> dict:
    """Envía el detalle del recibo generado al grupo de Telegram de Recibos y/o Pagos."""
    if not SERVIDOR:
        return {"ok": False, "error": "SERVIDOR=False"}

    pago = getattr(recibo, "pago", None)
    if pago is not None and getattr(pago, "registro_ficticio", False):
        return {"ok": False, "skipped": True, "error": "Pago ficticio omitido"}

    no_recibo = getattr(recibo, "recibo", None) or getattr(recibo, "id", "N/A")
    fecha_recibo = _formatear_fecha(getattr(recibo, "fecha", None))

    para = ""
    if hasattr(recibo, "recibo_para"):
        try:
            para = recibo.recibo_para() or ""
        except Exception:
            para = ""
    if not para and pago is not None and hasattr(pago, "boleta_para"):
        try:
            para = pago.boleta_para() or ""
        except Exception:
            para = ""
    para = para or "N/A"

    tipo_pago = getattr(pago, "tipo_pago", "") if pago else ""
    referencia = getattr(pago, "numero_referencia", "") if pago else ""
    sucursal_obj = getattr(recibo, "sucursal", None) or (getattr(pago, "sucursal", None) if pago else None)
    sucursal_nombre = getattr(sucursal_obj, "nombre", "") or ""
    cuota = getattr(recibo, "cuota", None)
    mes_cuota = getattr(cuota, "mes", None)

    monto_total = getattr(recibo, "total", None)
    if not monto_total and pago is not None:
        monto_total = getattr(pago, "monto", 0)
    aporte_capital = getattr(recibo, "aporte_capital", 0)
    interes_pagado = getattr(recibo, "interes_pagado", 0)
    mora_pagada = getattr(recibo, "mora_pagada", 0)
    facturado = "Sí" if getattr(recibo, "factura", False) else "No"

    lineas = [
        "🧾 <b>RECIBO DE PAGO · EL TELAR</b>",
        "",
        f"🔢 <b>No. Recibo:</b> #{esc(no_recibo)}",
        f"📅 <b>Fecha:</b> {esc(fecha_recibo)}",
        f"👤 <b>Para:</b> {esc(para)}",
    ]
    if tipo_pago:
        lineas.append(f"🏷️ <b>Tipo de pago:</b> {esc(tipo_pago)}")
    if referencia:
        lineas.append(f"🔖 <b>Referencia:</b> <code>{esc(referencia)}</code>")
    if mes_cuota is not None:
        lineas.append(f"📆 <b>Cuota No.:</b> {esc(mes_cuota)}")
    if sucursal_nombre:
        lineas.append(f"🏢 <b>Sucursal:</b> {esc(sucursal_nombre)}")

    lineas.extend([
        "",
        f"💵 <b>Total pagado:</b> {esc(_formatear_monto(monto_total))}",
        f"   • Capital: {esc(_formatear_monto(aporte_capital))}",
        f"   • Interés pagado: {esc(_formatear_monto(interes_pagado))}",
        f"   • Mora pagada: {esc(_formatear_monto(mora_pagada))}",
        f"📄 <b>Facturado:</b> {facturado}",
    ])

    pago_id = getattr(pago, "id", None)
    if pago_id:
        lineas.append("")
        lineas.append(
            f'🔗 <a href="https://www.ii-eltelarsa.com/financings/recibo/{pago_id}/">Ver recibo en plataforma</a>'
        )

    mensaje = "\n".join(lineas)

    chat_ids = get_chat_ids_for_scope("recibos")
    client = TelegramBotClient()
    resultado = client.send_to_many(chat_ids, mensaje, parse_mode="HTML")

    if resultado.get("ok"):
        log_system_event(
            message=f"Recibo #{no_recibo} ({para}) enviado por Telegram.",
            level_name="INFO",
            source="send_telegram_recibo",
            category_name="Telegram",
            metadata={
                "recibo_id": getattr(recibo, "id", None),
                "pago_id": pago_id,
                "sent_count": resultado.get("sent_count", 0),
            },
        )
    return resultado


# =========================================================================
# 6. ALERTAS DE ERRORES DE SISTEMA (TELAR - PROGRAMADORES)
# =========================================================================
def send_telegram_system_error(
    message: str,
    level_name: str = "ERROR",
    source: str = "Sistema",
    category_name: str = "General",
    traceback_text: str | None = None,
    metadata: dict | None = None,
    log_id=None,
) -> dict:
    """
    Notifica a los Programadores vía Telegram cuando `log_system_event` registra
    un evento con nivel ERROR o CRITICAL.

    Incluye protección contra recursión infinita si falla la propia API de Telegram.
    """
    if not SERVIDOR:
        return {"ok": False, "error": "SERVIDOR=False"}

    # Evitar bucles si el error proviene del propio módulo de Telegram
    cat_lower = str(category_name or "").strip().lower()
    src_str = str(source or "").strip()
    if cat_lower == "telegram" or src_str.startswith(("TelegramBotClient", "send_telegram_")):
        return {"ok": False, "skipped": True}

    if getattr(_error_notify_guard, "active", False):
        return {"ok": False, "skipped": True}

    _error_notify_guard.active = True
    try:
        nivel = str(level_name or "ERROR").upper()
        icono = "🔥" if nivel == "CRITICAL" else "🚨"
        ahora_str = _formatear_fecha_hora(timezone.now())
        msg_limpio = str(message or "").strip()
        if len(msg_limpio) > 1200:
            msg_limpio = msg_limpio[:1200] + "..."

        lineas = [
            f"{icono} <b>{esc(nivel)} DE SISTEMA · EL TELAR</b>",
            "",
        ]
        if log_id is not None:
            lineas.append(f"🆔 <b>Log ID:</b> #{esc(log_id)}")
        lineas.extend([
            f"⚙️ <b>Origen:</b> {esc(src_str or 'Sistema')}",
            f"📂 <b>Categoría:</b> {esc(category_name or 'General')}",
            f"🕒 <b>Fecha/Hora:</b> {esc(ahora_str)}",
            "",
            f"💬 <b>Mensaje:</b>\n{esc(msg_limpio)}",
        ])

        if traceback_text:
            tb_str = str(traceback_text).strip()
            if len(tb_str) > 1200:
                tb_str = "...\n" + tb_str[-1200:]
            lineas.append(f"\n🧾 <b>Traceback:</b>\n<pre>{esc(tb_str)}</pre>")

        if metadata:
            try:
                meta_str = json.dumps(metadata, ensure_ascii=False, default=str, indent=2)
            except Exception:
                meta_str = str(metadata)
            if len(meta_str) > 600:
                meta_str = meta_str[:600] + "\n..."
            lineas.append(f"\n📦 <b>Metadata:</b>\n<pre>{esc(meta_str)}</pre>")

        texto = "\n".join(lineas)
        chat_ids = get_chat_ids_for_scope("programador")
        # log_errors=False evita volver a llamar log_system_event en caso de fallo de red
        client = TelegramBotClient(log_errors=False)
        return client.send_to_many(chat_ids, texto, parse_mode="HTML")
    finally:
        _error_notify_guard.active = False


# =========================================================================
# 7. APP MÓVIL: BOLETAS DE CAMPO Y REVOCACIÓN DE DISPOSITIVOS
# =========================================================================
def send_telegram_boleta_movil(boleta, evento: str = "PENDIENTE") -> dict:
    """
    Notifica vía Telegram sobre eventos de boletas móviles:
      - 'PENDIENTE': cobrador adjuntó imagen y espera validación -> TELAR - RECIBOS Y/O PAGOS
      - 'VALIDADA': supervisor validó la boleta -> TELAR - RECIBOS Y/O PAGOS
      - 'RECHAZADA': supervisor rechazó la boleta -> TELAR - COBRANZA
    """
    if not SERVIDOR:
        return {"ok": False, "error": "SERVIDOR=False"}

    cobro = getattr(boleta, "cobro", None)
    cliente = getattr(cobro, "cliente", None) if cobro else None
    credito = getattr(cobro, "credito", None) if cobro else None
    cobrador = getattr(cobro, "cobrador", None) if cobro else None

    evento_up = str(evento or "PENDIENTE").upper()
    if evento_up == "VALIDADA":
        icono = "✅"
        titulo = "BOLETA MÓVIL VALIDADA"
        scope = "recibos"
    elif evento_up == "RECHAZADA":
        icono = "❌"
        titulo = "BOLETA MÓVIL RECHAZADA"
        scope = "cobranza"
    else:
        icono = "📸"
        titulo = "NUEVA BOLETA MÓVIL POR VALIDAR"
        scope = "recibos"

    nombre_cliente = cliente.get_full_name() if hasattr(cliente, "get_full_name") else str(cliente or "N/A")
    nombre_cobrador = cobrador.get_full_name() if hasattr(cobrador, "get_full_name") else str(cobrador or "N/A")
    codigo_credito = getattr(credito, "codigo_credito", None) or (f"ID {credito.id}" if credito else "N/A")
    monto_str = _formatear_monto(getattr(cobro, "monto_quetzales", 0) if cobro else 0)
    referencia = getattr(boleta, "numero_referencia", "N/A")

    lineas = [
        f"{icono} <b>{titulo}</b>",
        "",
        f"🔖 <b>Referencia:</b> <code>{esc(referencia)}</code>",
        f"💳 <b>Crédito:</b> {esc(codigo_credito)}",
        f"👤 <b>Cliente:</b> {esc(nombre_cliente)}",
        f"🧑‍💼 <b>Cobrador:</b> {esc(nombre_cobrador)}",
        f"💵 <b>Monto:</b> {esc(monto_str)}",
    ]

    if evento_up == "RECHAZADA" and getattr(boleta, "motivo_rechazo", ""):
        lineas.append(f"⚠️ <b>Motivo:</b> {esc(boleta.motivo_rechazo)}")
    if evento_up == "VALIDADA" and getattr(boleta, "pago_vinculado_id", None):
        lineas.append(f"🧾 <b>Pago creado:</b> #{esc(boleta.pago_vinculado_id)}")

    url_img = boleta.get_url_imagen() if hasattr(boleta, "get_url_imagen") else None
    if url_img:
        lineas.append(f'🖼️ <a href="{esc(url_img)}">Ver foto de boleta</a>')

    lineas.append('🔗 <a href="https://www.ii-eltelarsa.com/movil/boletas/">Abrir bandeja de boletas</a>')
    texto = "\n".join(lineas)

    chat_ids = get_chat_ids_for_scope(scope)
    client = TelegramBotClient()
    return client.send_to_many(chat_ids, texto, parse_mode="HTML")


def send_telegram_dispositivo_revocado(dispositivo, actor) -> dict:
    """Notifica a los Administradores cuando se revoca o reactiva un dispositivo móvil."""
    if not SERVIDOR:
        return {"ok": False, "error": "SERVIDOR=False"}

    icono = "🚫" if dispositivo.revocado else "✅"
    accion = "DISPOSITIVO MÓVIL REVOCADO" if dispositivo.revocado else "DISPOSITIVO MÓVIL REACTIVADO"
    cobrador = dispositivo.cobrador.get_full_name() if hasattr(dispositivo.cobrador, "get_full_name") else str(dispositivo.cobrador)
    supervisor = actor.get_full_name() if hasattr(actor, "get_full_name") else str(actor)

    texto = "\n".join([
        f"{icono} <b>{accion}</b>",
        "",
        f"📱 <b>Equipo:</b> {esc(dispositivo.nombre or 'Sin nombre')}",
        f"🆔 <b>Device ID:</b> <code>{esc(dispositivo.device_id)}</code>",
        f"👤 <b>Cobrador:</b> {esc(cobrador)}",
        f"🛡️ <b>Ejecutado por:</b> {esc(supervisor)}",
        f"🕒 <b>Fecha/Hora:</b> {esc(_formatear_fecha_hora(timezone.now()))}",
    ])

    chat_ids = get_chat_ids_for_scope("admins")
    client = TelegramBotClient()
    return client.send_to_many(chat_ids, texto, parse_mode="HTML")
