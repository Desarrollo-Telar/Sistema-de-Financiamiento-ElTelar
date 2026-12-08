import traceback

# IMPORTS DEL PROYECTO
from apps.actividades.models import DetalleInformeCobranza
from apps.actividades.utils import log_system_event
from project.settings import SERVIDOR
from project.telegram_bot import send_telegram_recordatorio_cobranza


# RECORDATORIOS DIARIOS DE COBRANZA (VÍA TELEGRAM)
def send_email_recordatorio_cobranza(models):
    if not SERVIDOR:
        return

    try:
        detalle_informe = DetalleInformeCobranza.objects.filter(
            cobranza__id=models.id
        ).first()
        return send_telegram_recordatorio_cobranza(
            cobranza=models,
            detalle_informe=detalle_informe,
        )
    except Exception as e:
        log_system_event(
            message=f"Error al enviar recordatorio de cobranza por Telegram para {getattr(models, 'credito', '')}: {e}",
            level_name="ERROR",
            source="Cobranza Service",
            category_name="Telegram",
            traceback=traceback.format_exc(),
        )
        return
