import html
import os
import traceback
from typing import Iterable

import requests
from django.conf import settings

from apps.actividades.utils import log_system_event

TELEGRAM_MAX_MESSAGE_LENGTH = 4096


def esc(value) -> str:
    """Escapa texto dinámico para uso seguro con parse_mode='HTML' en Telegram."""
    if value is None:
        return ""
    return html.escape(str(value), quote=False)


def parse_chat_ids(raw_value) -> list[str]:
    """Convierte una cadena separada por comas/espacios o iterable en una lista única de chat_ids."""
    if not raw_value:
        return []

    if isinstance(raw_value, (list, tuple, set)):
        items = raw_value
    else:
        items = str(raw_value).replace(";", ",").split(",")

    resultado = []
    vistos = set()
    for item in items:
        cid = str(item).strip().strip('"').strip("'").strip()
        if cid and cid not in vistos:
            vistos.add(cid)
            resultado.append(cid)
    return resultado


def get_chat_ids_for_scope(scope: str = "default", users: Iterable | None = None) -> list[str]:
    """
    Resuelve los chat_ids de Telegram según el alcance:
      - 'admins': TELEGRAM_ADMIN_CHAT_IDS -> fallback TELEGRAM_CHAT_ID
      - 'programador': TELEGRAM_PROGRAMADOR_CHAT_IDS -> TELEGRAM_ADMIN_CHAT_IDS -> TELEGRAM_CHAT_ID
      - 'cobranza': TELEGRAM_COBRANZA_CHAT_IDS -> TELEGRAM_ADMIN_CHAT_IDS -> TELEGRAM_CHAT_ID
      - 'default': TELEGRAM_CHAT_ID -> TELEGRAM_ADMIN_CHAT_IDS

    Si además se pasan instancias de `User` que tengan un atributo `telegram_chat_id`,
    se incluyen automáticamente sin duplicados.
    """
    chat_ids: list[str] = []

    if users:
        for u in users:
            user_cid = getattr(u, "telegram_chat_id", None)
            if user_cid:
                chat_ids.extend(parse_chat_ids(user_cid))

    default_ids = parse_chat_ids(
        getattr(settings, "TELEGRAM_CHAT_ID", "") or os.getenv("TELEGRAM_CHAT_ID", "")
    )
    admin_ids = parse_chat_ids(
        getattr(settings, "TELEGRAM_ADMIN_CHAT_IDS", "") or os.getenv("TELEGRAM_ADMIN_CHAT_IDS", "")
    )
    prog_ids = parse_chat_ids(
        getattr(settings, "TELEGRAM_PROGRAMADOR_CHAT_IDS", "")
        or os.getenv("TELEGRAM_PROGRAMADOR_CHAT_IDS", "")
    )
    cobranza_ids = parse_chat_ids(
        getattr(settings, "TELEGRAM_COBRANZA_CHAT_IDS", "")
        or os.getenv("TELEGRAM_COBRANZA_CHAT_IDS", "")
    )
    recibos_ids = parse_chat_ids(
        getattr(settings, "TELEGRAM_RECIBOS_CHAT_IDS", "")
        or os.getenv("TELEGRAM_RECIBOS_CHAT_IDS", "")
    )

    if scope == "admins":
        scope_ids = admin_ids or default_ids
    elif scope == "programador":
        scope_ids = prog_ids or admin_ids or default_ids
    elif scope == "cobranza":
        scope_ids = cobranza_ids or admin_ids or default_ids
    elif scope == "recibos":
        scope_ids = recibos_ids or admin_ids or default_ids
    else:
        scope_ids = default_ids or admin_ids

    chat_ids.extend(scope_ids)
    return parse_chat_ids(chat_ids)


def split_telegram_message(text: str, max_length: int = TELEGRAM_MAX_MESSAGE_LENGTH) -> list[str]:
    """Divide mensajes largos en bloques <= 4096 caracteres respetando saltos de línea."""
    if not text:
        return []
    if len(text) <= max_length:
        return [text]

    chunks = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(line) > max_length:
            if current:
                chunks.append(current.rstrip())
                current = ""
            for start in range(0, len(line), max_length - 10):
                chunks.append(line[start : start + max_length - 10])
            continue

        if len(current) + len(line) > max_length:
            if current:
                chunks.append(current.rstrip())
            current = line
        else:
            current += line

    if current.strip():
        chunks.append(current.rstrip())

    return chunks


class TelegramBotClient:
    """Cliente HTTP ligero para interactuar con la Bot API de Telegram."""

    def __init__(self, token: str | None = None, log_errors: bool = True):
        self.token = (
            token
            if token is not None
            else (getattr(settings, "TELEGRAM_BOT_TOKEN", "") or os.getenv("TELEGRAM_BOT_TOKEN", ""))
        ).strip().strip('"').strip("'")
        self.enabled = bool(getattr(settings, "TELEGRAM_ENABLED", True))
        self.api_base = (
            getattr(settings, "TELEGRAM_API_BASE_URL", "https://api.telegram.org")
            .rstrip("/")
        )
        self.timeout = int(getattr(settings, "TELEGRAM_TIMEOUT", 10))
        self.log_errors = log_errors

    @property
    def is_configured(self) -> bool:
        return bool(self.enabled and self.token)

    def _build_url(self, method: str) -> str:
        return f"{self.api_base}/bot{self.token}/{method}"

    def get_me(self) -> dict:
        if not self.token:
            return {"ok": False, "error": "TELEGRAM_BOT_TOKEN no está configurado."}
        try:
            resp = requests.get(self._build_url("getMe"), timeout=self.timeout)
            return resp.json()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_updates(self, offset: int | None = None, limit: int = 50) -> dict:
        if not self.token:
            return {"ok": False, "error": "TELEGRAM_BOT_TOKEN no está configurado."}
        params = {"limit": limit}
        if offset is not None:
            params["offset"] = offset
        try:
            resp = requests.get(self._build_url("getUpdates"), params=params, timeout=self.timeout)
            return resp.json()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def send_message(
        self,
        chat_id: str | int,
        text: str,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> dict:
        if not self.enabled:
            return {"ok": False, "error": "El envío por Telegram está deshabilitado (TELEGRAM_ENABLED=False)."}

        if not self.token:
            if self.log_errors:
                log_system_event(
                    message="No se pudo enviar mensaje a Telegram: TELEGRAM_BOT_TOKEN no está configurado.",
                    level_name="WARNING",
                    source="TelegramBotClient",
                    category_name="Telegram",
                )
            return {"ok": False, "error": "TELEGRAM_BOT_TOKEN no está configurado en el entorno."}

        chat_id_str = str(chat_id or "").strip()
        if not chat_id_str:
            return {"ok": False, "error": "No se proporcionó un chat_id válido."}

        chunks = split_telegram_message(text)
        if not chunks:
            return {"ok": False, "error": "El mensaje de Telegram está vacío."}

        last_response = None
        for chunk in chunks:
            payload = {
                "chat_id": chat_id_str,
                "text": chunk,
                "disable_web_page_preview": disable_web_page_preview,
            }
            if parse_mode:
                payload["parse_mode"] = parse_mode

            try:
                response = requests.post(
                    self._build_url("sendMessage"),
                    json=payload,
                    timeout=self.timeout,
                )
                try:
                    data = response.json()
                except ValueError:
                    data = {
                        "ok": False,
                        "status_code": response.status_code,
                        "description": response.text[:300],
                    }

                if not response.ok or not data.get("ok"):
                    descripcion = data.get("description") or f"HTTP {response.status_code}"
                    if self.log_errors:
                        log_system_event(
                            message=f"Error de API Telegram al enviar a chat_id={chat_id_str}: {descripcion}",
                            level_name="ERROR",
                            source="TelegramBotClient",
                            category_name="Telegram",
                            metadata={"chat_id": chat_id_str, "response": data},
                        )
                    return {"ok": False, "error": descripcion, "response": data}

                last_response = data

            except requests.exceptions.RequestException as exc:
                if self.log_errors:
                    log_system_event(
                        message=f"Error de conexión con Telegram API (chat_id={chat_id_str}): {exc}",
                        level_name="ERROR",
                        source="TelegramBotClient",
                        category_name="Telegram",
                        traceback=traceback.format_exc(),
                        metadata={"chat_id": chat_id_str},
                    )
                return {"ok": False, "error": f"Error de conexión con Telegram: {exc}"}

        return {"ok": True, "response": last_response}

    def send_to_many(
        self,
        chat_ids: Iterable[str | int],
        text: str,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> dict:
        destinos = parse_chat_ids(list(chat_ids) if chat_ids else [])
        if not destinos:
            if self.log_errors:
                log_system_event(
                    message="No se enviaron mensajes de Telegram: no hay chat_ids configurados (defina TELEGRAM_CHAT_ID en .env).",
                    level_name="WARNING",
                    source="TelegramBotClient",
                    category_name="Telegram",
                )
            return {
                "ok": False,
                "sent_count": 0,
                "failed_count": 0,
                "chat_ids": [],
                "errors": ["No hay chat_ids de Telegram configurados (configure TELEGRAM_CHAT_ID en .env)."],
            }

        sent_count = 0
        failed_count = 0
        errors = []

        for cid in destinos:
            res = self.send_message(
                chat_id=cid,
                text=text,
                parse_mode=parse_mode,
                disable_web_page_preview=disable_web_page_preview,
            )
            if res.get("ok"):
                sent_count += 1
            else:
                failed_count += 1
                errors.append(f"chat_id {cid}: {res.get('error', 'Error desconocido')}")

        return {
            "ok": sent_count > 0,
            "sent_count": sent_count,
            "failed_count": failed_count,
            "chat_ids": destinos,
            "errors": errors,
        }
