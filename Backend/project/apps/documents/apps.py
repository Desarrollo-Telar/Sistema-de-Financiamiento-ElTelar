from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.documents'

    def ready(self):
        from project.storage_cleanup import connect_file_cleanup_signals

        connect_file_cleanup_signals()
