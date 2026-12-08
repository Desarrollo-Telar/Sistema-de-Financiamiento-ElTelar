from django.core.management.base import BaseCommand

from project.telegram_bot import TelegramBotClient, get_chat_ids_for_scope


class Command(BaseCommand):
    help = (
        "Verifica la conexión con el bot de Telegram, lista los chat_id recientes "
        "(usuarios o grupos que escribieron al bot) y permite enviar un mensaje de prueba."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--test",
            nargs="?",
            const="__DEFAULT__",
            default=None,
            help="Envía un mensaje de prueba al chat_id indicado (o a TELEGRAM_CHAT_ID si se omite).",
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
            self.stdout.write("\nChats recientes detectados (use cualquiera como TELEGRAM_CHAT_ID):")
            for cid, info in chats_encontrados.items():
                user_part = f" (@{info['username']})" if info["username"] else ""
                self.stdout.write(f"  - chat_id: {cid} | tipo: {info['type']} | nombre: {info['title']}{user_part}")
        else:
            self.stdout.write(
                self.style.WARNING(
                    "\nNo hay mensajes recientes en getUpdates. "
                    "Envíe /start a @iieltelar_bot (o agréguelo a un grupo y escriba un mensaje) y vuelva a ejecutar este comando."
                )
            )

        # 3. Enviar mensaje de prueba si se solicitó --test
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
