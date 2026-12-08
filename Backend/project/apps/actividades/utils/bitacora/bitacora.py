# logging_utils.py
from apps.actividades.models import SystemLog, LogLevel, LogCategory

def log_system_event(message, level_name="INFO", source="Sistema", category_name="General", traceback=None, metadata=None):
    """
    Registra un evento en la bitácora del sistema
    """
    level, _ = LogLevel.objects.get_or_create(
        name=level_name.upper(),
        defaults={
            'description': f'Nivel {level_name}',
            'priority': {
                'DEBUG': 10,
                'INFO': 20,
                'WARNING': 30,
                'ERROR': 40,
                'CRITICAL': 50
            }.get(level_name.upper(), 2)
        }
    )
    
    category, _ = LogCategory.objects.get_or_create(
        name=category_name,
        defaults={'description': f'Eventos de {category_name}'}
    )
    
    log_entry = SystemLog.objects.create(
        level=level,
        source=source,
        message=message,
        category=category,
        traceback=traceback,
        metadata=metadata or {}
    )

    # Notificar automáticamente a los programadores por Telegram cuando se registra un error
    if str(level_name or "").upper() in ("ERROR", "CRITICAL"):
        try:
            from project.telegram_bot import send_telegram_system_error

            send_telegram_system_error(
                message=message,
                level_name=level_name,
                source=source,
                category_name=category_name,
                traceback_text=traceback,
                metadata=metadata or {},
                log_id=log_entry.id,
            )
        except Exception:
            pass

    return log_entry

def log_user_action(user, action, details, request=None, category_name="General", metadata=None):
    """
    Registra una acción de usuario manualmente
    """
    from apps.actividades.models import UserLog, LogCategory
    
    ip = None
    user_agent = None
    
    if request:
        ip = request.META.get('REMOTE_ADDR')
        user_agent = request.META.get('HTTP_USER_AGENT')
    
    category, _ = LogCategory.objects.get_or_create(
        name=category_name,
        defaults={'description': f'Acciones de usuario en {category_name}'}
    )
    
    UserLog.objects.create(
        user=user,
        action=action,
        details=details,
        ip_address=ip,
        user_agent=user_agent,
        category=category,
        metadata=metadata or {}
    )