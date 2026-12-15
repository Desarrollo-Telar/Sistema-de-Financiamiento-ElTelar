from django.apps import AppConfig


class PicturesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.pictures'

    def ready(self):
        from project.storage_cleanup import connect_file_cleanup_signals

        connect_file_cleanup_signals()
