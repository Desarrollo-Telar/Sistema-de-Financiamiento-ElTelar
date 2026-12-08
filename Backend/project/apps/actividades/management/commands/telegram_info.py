from django.core.management.base import BaseCommand
from django.utils import timezone

from project.telegram_bot import TelegramBotClient, get_chat_ids_for_scope


class Command(BaseCommand):
    help = (
        "Verifica la conexión con el bot de Telegram, lista los chat_id recientes "
        "(usuarios o grupos que escribieron al bot) y permite enviar mensajes de prueba."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--test",
            nargs="?",
            const="__DEFAULT__",
            default=None,
            help="Envía un mensaje de prueba al chat_id indicado (o a TELEGRAM_CHAT_ID si se omite).",
        )
        parser.add_argument(
            "--test-all",
            action="store_true",
            help="Envía un mensaje de prueba realista a cada canal configurado (default, admins, programador y cobranza).",
        )

    def handle(self, *args, **options):
        client = TelegramBotClient()

        if not client.token:
            self.stderr.write(
                self.style.ERROR("TELEGRAM_BOT_TOKEN no está configurado en las variables de entorno.")
            )
            return

        # 1. Verificar bot (getMe)
        me = client.get_me()
        if not me.get("ok"):
            self.stderr.write(
                self.style.ERROR(f"No se pudo conectar con Telegram: {me.get('error') or me}")
            )
            return

        bot = me.get("result", {})
        self.stdout.write(
            self.style.SUCCESS(
                f"Bot conectado: @{bot.get('username')} ({bot.get('first_name')}) [ID: {bot.get('id')}]"
            )
        )

        # Mostrar configuración activa de chat_ids
        self.stdout.write("\nConfiguración activa en entorno:")
        for scope, etiqueta in (
            ("default", "TELEGRAM_CHAT_ID (General)"),
            ("admins", "TELEGRAM_ADMIN_CHAT_IDS (Códigos)"),
            ("programador", "TELEGRAM_PROGRAMADOR_CHAT_IDS (Sesiones, Cuotas y Errores)"),
            ("cobranza", "TELEGRAM_COBRANZA_CHAT_IDS (Cobranza)"),
            ("recibos", "TELEGRAM_RECIBOS_CHAT_IDS (Recibos y/o Pagos)"),
        ):
            ids = get_chat_ids_for_scope(scope)
            self.stdout.write(f"  - {etiqueta}: {', '.join(ids) if ids else '(sin configurar)'}")

        # 2. Listar chats recientes (getUpdates)
        updates = client.get_updates()
        chats_encontrados = {}
        if updates.get("ok"):
            for upd in updates.get("result", []):
                msg = (
                    upd.get("message")
                    or upd.get("edited_message")
                    or upd.get("channel_post")
                    or (upd.get("my_chat_member") or {})
                )
                chat = msg.get("chat") if isinstance(msg, dict) else None
                if chat and chat.get("id") is not None:
                    cid = str(chat["id"])
                    titulo = (
                        chat.get("title")
                        or f"{chat.get('first_name', '')} {chat.get('last_name', '')}".strip()
                        or chat.get("username")
                        or "Sin nombre"
                    )
                    chats_encontrados[cid] = {
                        "type": chat.get("type", "desconocido"),
                        "title": titulo,
                        "username": chat.get("username", ""),
                    }

        if chats_encontrados:
            self.stdout.write("\nChats recientes detectados:")
            for cid, info in chats_encontrados.items():
                user_part = f" (@{info['username']})" if info["username"] else ""
                self.stdout.write(
                    f"  - chat_id: {cid} | tipo: {info['type']} | nombre: {info['title']}{user_part}"
                )
        else:
            self.stdout.write(
                self.style.WARNING(
                    "\nNo hay mensajes recientes en getUpdates. "
                    "Envíe /start a @iieltelar_bot (o agréguelo a un grupo y escriba un mensaje) y vuelva a ejecutar este comando."
                )
            )

        # 3. Pruebas por cada grupo (--test-all)
        if options.get("test_all"):
            ahora = timezone.localtime(timezone.now()).strftime("%d/%m/%Y %H:%M:%S")
            pruebas = [
                (
                    "default",
                    "Chat General (TELEGRAM_CHAT_ID)",
                    (
                        "✅ <b>PRUEBA · CHAT GENERAL</b>\n\n"
                        f"Bot <b>@{bot.get('username')}</b> conectado correctamente.\n"
                        f"🕒 <b>Fecha/Hora:</b> {ahora}"
                    ),
                ),
                (
                    "admins",
                    "Administradores (TELEGRAM_ADMIN_CHAT_IDS)",
                    (
                        "🔐 <b>PRUEBA · CÓDIGO DE VERIFICACIÓN (ADMINISTRADORES)</b>\n\n"
                        "👤 <b>Solicitante:</b> Usuario de Prueba (Asesor de Crédito)\n"
                        "📌 <b>Acción:</b> Omitir evaluación previa en registro de cliente\n"
                        f"🕒 <b>Fecha/Hora:</b> {ahora}\n\n"
                        "🔑 <b>Código de prueba:</b> <code>482910</code>"
                    ),
                ),
                (
                    "programador",
                    "Programadores (TELEGRAM_PROGRAMADOR_CHAT_IDS)",
                    (
                        "🟢 <b>PRUEBA · SESIONES Y CUOTAS (PROGRAMADORES)</b>\n\n"
                        "👤 <b>Usuario:</b> Usuario de Prueba (<code>admin</code>)\n"
                        "📌 <b>Evento:</b> INGRESADO AL SISTEMA\n"
                        "📅 <b>Cuotas diarias:</b> Canal listo para reportes de vencimiento y fecha límite\n"
                        f"🕒 <b>Fecha/Hora:</b> {ahora}"
                    ),
                ),
                (
                    "cobranza",
                    "Cobranza (TELEGRAM_COBRANZA_CHAT_IDS)",
                    (
                        "📢 <b>PRUEBA · RECORDATORIO DE COBRANZA</b>\n\n"
                        "💳 <b>Crédito:</b> CRED-PRUEBA-001\n"
                        "👤 <b>Cliente:</b> Cliente de Prueba\n"
                        "💰 <b>Saldo pendiente:</b> Q 1,250.00\n"
                        f"🕒 <b>Fecha/Hora:</b> {ahora}\n\n"
                        "<i>Canal de cobranza verificado correctamente.</i>"
                    ),
                ),
                (
                    "recibos",
                    "Recibos y/o Pagos (TELEGRAM_RECIBOS_CHAT_IDS)",
                    (
                        "🧾 <b>PRUEBA · RECIBO DE PAGO</b>\n\n"
                        "🔢 <b>No. Recibo:</b> #9999\n"
                        "👤 <b>Para:</b> Cliente de Prueba - CRED-PRUEBA-001\n"
                        "💵 <b>Total pagado:</b> Q 1,500.00\n"
                        "   • Capital: Q 1,200.00\n"
                        "   • Interés pagado: Q 300.00\n"
                        "   • Mora pagada: Q 0.00\n"
                        f"🕒 <b>Fecha/Hora:</b> {ahora}\n\n"
                        "<i>Canal de recibos y pagos verificado correctamente.</i>"
                    ),
                ),
                (
                    "programador",
                    "Alertas de Errores de Sistema (TELEGRAM_PROGRAMADOR_CHAT_IDS)",
                    (
                        "🚨 <b>PRUEBA · ERROR DE SISTEMA</b>\n\n"
                        "⚙️ <b>Origen:</b> telegram_info --test-all\n"
                        "📂 <b>Categoría:</b> Sistema\n"
                        f"🕒 <b>Fecha/Hora:</b> {ahora}\n\n"
                        "💬 <b>Mensaje:</b>\nPrueba de notificación automática de <code>log_system_event</code> hacia Programadores."
                    ),
                ),
            ]

            self.stdout.write("\nEjecutando pruebas por canal:")
            for scope, nombre, texto in pruebas:
                destinos = get_chat_ids_for_scope(scope)
                if not destinos:
                    self.stdout.write(self.style.WARNING(f"  [OMITIDO] {nombre}: sin chat_id configurado."))
                    continue

                res = client.send_to_many(destinos, texto)
                if res.get("ok"):
                    self.stdout.write(
                        self.style.SUCCESS(f"  [OK] {nombre} -> enviado a {', '.join(destinos)}")
                    )
                else:
                    self.stderr.write(
                        self.style.ERROR(f"  [ERROR] {nombre} ({', '.join(destinos)}) -> {res.get('errors')}")
                    )
            return

        # 4. Enviar mensaje de prueba puntual si se solicitó --test
        test_arg = options.get("test")
        if test_arg is not None:
            if test_arg == "__DEFAULT__":
                destinos = get_chat_ids_for_scope("default")
            else:
                destinos = [str(test_arg).strip()]

            if not destinos:
                self.stderr.write(
                    self.style.ERROR(
                        "No hay chat_id configurado. Pase uno con --test <chat_id> o defina TELEGRAM_CHAT_ID en .env."
                    )
                )
                return

            res = client.send_to_many(
                destinos,
                "✅ <b>Conexión exitosa con El Telar</b>\nEl bot de Telegram está listo para enviar códigos, alertas de sesión y recordatorios diarios.",
            )
            if res.get("ok"):
                self.stdout.write(
                    self.style.SUCCESS(f"\nMensaje de prueba enviado correctamente a: {', '.join(destinos)}")
                )
            else:
                self.stderr.write(
                    self.style.ERROR(f"\nError al enviar mensaje de prueba: {res.get('errors')}")
                )
