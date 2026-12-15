import logging
import os

from django.apps import apps
from django.conf import settings
from django.core.files.storage import default_storage
from django.db import OperationalError, ProgrammingError, models, transaction
from django.db.models.signals import post_delete, post_save, pre_save

logger = logging.getLogger(__name__)

_SIGNALS_CONNECTED = False
_FILE_FIELDS_CACHE = None


def get_minio_bucket_name() -> str:
    return getattr(settings, "AWS_STORAGE_BUCKET_NAME", None) or "asiatrip"


def is_minio_enabled() -> bool:
    default_storage_setting = getattr(settings, "DEFAULT_FILE_STORAGE", "") or ""
    default_lower = str(default_storage_setting).lower()
    if "s3" in default_lower or "minio" in default_lower:
        return True

    storages_setting = getattr(settings, "STORAGES", None) or {}
    default_backend = str((storages_setting.get("default") or {}).get("BACKEND", "")).lower()
    return "s3" in default_backend or "minio" in default_backend


def normalize_object_name(file_name) -> str:
    if not file_name:
        return ""
    return str(file_name).strip().replace("\\", "/").lstrip("/")


def _get_file_fields(model) -> list[models.FileField]:
    return [
        field
        for field in model._meta.concrete_fields
        if isinstance(field, models.FileField)
    ]


def _get_all_model_file_fields() -> list[tuple[type[models.Model], str]]:
    global _FILE_FIELDS_CACHE
    if _FILE_FIELDS_CACHE is not None:
        return _FILE_FIELDS_CACHE

    pairs: list[tuple[type[models.Model], str]] = []
    for model in apps.get_models():
        if model._meta.proxy or model._meta.abstract:
            continue
        for field in _get_file_fields(model):
            pairs.append((model, field.name))

    if apps.ready:
        _FILE_FIELDS_CACHE = pairs
    return pairs


def is_file_still_referenced(file_name: str) -> bool:
    """Devuelve True si algún registro en base de datos todavía apunta al mismo archivo."""
    normalized = normalize_object_name(file_name)
    if not normalized:
        return False

    candidates = {normalized}
    if str(file_name).strip() != normalized:
        candidates.add(str(file_name).strip())

    for model, field_name in _get_all_model_file_fields():
        try:
            if model._base_manager.filter(**{f"{field_name}__in": candidates}).exists():
                return True
        except (OperationalError, ProgrammingError):
            continue
        except Exception as exc:
            logger.debug(
                "No se pudo verificar referencia de archivo %s en %s.%s: %s",
                normalized,
                model._meta.label,
                field_name,
                exc,
            )
    return False


def _delete_local_media_file(object_name: str) -> bool:
    media_root = getattr(settings, "MEDIA_ROOT", None)
    if not media_root:
        return False

    try:
        real_media_root = os.path.realpath(str(media_root))
        candidate_path = os.path.realpath(os.path.join(real_media_root, object_name))
        if os.path.commonpath([real_media_root, candidate_path]) != real_media_root:
            return False
        if os.path.isfile(candidate_path):
            os.remove(candidate_path)
            return True
    except Exception as exc:
        logger.warning("Error al eliminar archivo local '%s': %s", object_name, exc)
    return False


def _delete_from_minio(object_name: str) -> bool:
    if not is_minio_enabled():
        return False

    bucket_name = get_minio_bucket_name()
    try:
        from project.database_store import minio_client

        minio_client.remove_object(bucket_name, object_name)
        logger.info("Archivo eliminado de MinIO (%s): %s", bucket_name, object_name)
        return True
    except Exception as exc:
        logger.warning(
            "Error al eliminar objeto '%s' del bucket MinIO '%s': %s",
            object_name,
            bucket_name,
            exc,
        )
        return False


def delete_file_everywhere(
    file_name,
    storage=None,
    check_references: bool = True,
) -> bool:
    """
    Elimina un archivo del storage configurado de Django, del bucket MinIO (asiatrip)
    y de MEDIA_ROOT si existiera una copia local.
    """
    object_name = normalize_object_name(file_name)
    if not object_name:
        return False

    if check_references and is_file_still_referenced(object_name):
        logger.debug(
            "Se conserva el archivo '%s' porque aún está referenciado por otro registro.",
            object_name,
        )
        return False

    deleted = False
    target_storage = storage or default_storage

    try:
        target_storage.delete(object_name)
        deleted = True
    except Exception as exc:
        logger.warning(
            "Error al eliminar archivo '%s' mediante storage %s: %s",
            object_name,
            target_storage.__class__.__name__,
            exc,
        )

    if _delete_from_minio(object_name):
        deleted = True

    if _delete_local_media_file(object_name):
        deleted = True

    return deleted


def schedule_file_deletion(
    file_name,
    storage=None,
    check_references: bool = True,
) -> None:
    """Programa la eliminación física tras confirmar la transacción de base de datos."""
    object_name = normalize_object_name(file_name)
    if not object_name:
        return

    transaction.on_commit(
        lambda name=object_name, st=storage, check=check_references: delete_file_everywhere(
            name,
            storage=st,
            check_references=check,
        )
    )


def _capture_old_files(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw or not instance.pk:
        return

    file_fields = _get_file_fields(sender)
    if not file_fields:
        return

    if update_fields is not None:
        file_fields = [f for f in file_fields if f.name in update_fields]
        if not file_fields:
            return

    field_names = [f.name for f in file_fields]
    try:
        old_values = (
            sender._base_manager.filter(pk=instance.pk)
            .values(*field_names)
            .first()
        )
    except (OperationalError, ProgrammingError):
        return

    if not old_values:
        return

    instance._storage_cleanup_old_files = {
        field.name: (old_values.get(field.name) or "", field.storage)
        for field in file_fields
    }


def _cleanup_replaced_files(sender, instance, created, raw=False, update_fields=None, **kwargs):
    old_files = getattr(instance, "_storage_cleanup_old_files", None)
    if old_files is not None:
        delattr(instance, "_storage_cleanup_old_files")

    if raw or created or not old_files:
        return

    deferred = instance.get_deferred_fields()
    for field_name, (old_name, storage) in old_files.items():
        if not old_name:
            continue
        if update_fields is not None and field_name not in update_fields:
            continue
        if field_name in deferred:
            continue

        current_file = getattr(instance, field_name, None)
        new_name = getattr(current_file, "name", None) or ""
        if normalize_object_name(old_name) != normalize_object_name(new_name):
            schedule_file_deletion(old_name, storage=storage, check_references=True)


def _cleanup_deleted_files(sender, instance, **kwargs):
    file_fields = _get_file_fields(sender)
    if not file_fields:
        return

    deferred = instance.get_deferred_fields()
    for field in file_fields:
        if field.name in deferred:
            continue
        field_file = getattr(instance, field.name, None)
        file_name = getattr(field_file, "name", None) or ""
        if file_name:
            schedule_file_deletion(file_name, storage=field.storage, check_references=True)


def connect_file_cleanup_signals() -> None:
    """Conecta las señales globales de limpieza para todos los modelos con FileField/ImageField."""
    global _SIGNALS_CONNECTED, _FILE_FIELDS_CACHE
    _FILE_FIELDS_CACHE = None

    for model in apps.get_models():
        if model._meta.proxy or model._meta.abstract:
            continue
        if not _get_file_fields(model):
            continue

        label = model._meta.label_lower
        pre_save.connect(
            _capture_old_files,
            sender=model,
            dispatch_uid=f"storage_cleanup_pre_save_{label}",
        )
        post_save.connect(
            _cleanup_replaced_files,
            sender=model,
            dispatch_uid=f"storage_cleanup_post_save_{label}",
        )
        post_delete.connect(
            _cleanup_deleted_files,
            sender=model,
            dispatch_uid=f"storage_cleanup_post_delete_{label}",
        )

    _SIGNALS_CONNECTED = True
