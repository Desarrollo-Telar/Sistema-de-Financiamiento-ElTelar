

from pathlib import Path
import os.path
import os
import sys

from datetime import timedelta

# Cargar variables desde .env si python-dotenv está disponible
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

# Application definition
from .apps_instaladas import INSTALLED_APPS_MODELS, INSTALLED_APPS_REST
# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.0/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv("SECRET_KEY")

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = True
SERVIDOR = True
ALLOWED_HOSTS = ['*']




INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'whitenoise.runserver_nostatic',
    'crispy_forms',
    'coreapi', 
    'django_celery_beat',
    'django.contrib.sites',
    'django_redis',
    'storages',
    'dashboard',
    #'modelos',
]
INSTALLED_APPS += INSTALLED_APPS_MODELS + INSTALLED_APPS_REST
SITE_ID = 1

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    # WhiteNoise 
    "whitenoise.middleware.WhiteNoiseMiddleware",
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # MIDDLEWARE 
    'project.middleware.AutoLogoutMiddleware',
    'project.middleware.RestrictedAccessByTimeMiddleware',
    'project.middleware.SucursalMiddleware',
    #'project.middleware.UserActionLoggingMiddleware',
    
]

# Modo de mantenimiento
MAINTENANCE_MODE = False  # Cambia a False para desactivar el modo de mantenimiento

# Configura el tiempo de expiración de la sesión a 45 minutos
SESSION_COOKIE_AGE = 2700  # 45 minutos en segundos

# Define que la sesión se cierre cuando el navegador se cierre
SESSION_EXPIRE_AT_BROWSER_CLOSE = True





# Definir las horas de acceso permitido
ALLOWED_ACCESS_START_HOUR = 1   # Hora de inicio permitida (01:00 AM)
ALLOWED_ACCESS_END_HOUR = 23    # Hora de fin permitida (11:00 PM)

EXEMPT_PATHS = [
    '/admin/',
   
]

# ------------------------------------------------------------------------ #
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': False,
    'BLACKLIST_AFTER_ROTATION': False,
}

# Ventana máxima de operación offline para la app móvil (horas)
OFFLINE_MAX_HORAS = int(os.getenv('OFFLINE_MAX_HORAS', 72))


REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'rest_framework.schemas.coreapi.AutoSchema',
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.ScopedRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'login': '10/min',
        'movil_sync': '120/min',
    },
    #'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.LimitOffsetPagination',
    #'PAGE_SIZE': 20,

    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.BasicAuthentication',
        'rest_framework.authentication.SessionAuthentication',
        'rest_framework.authentication.TokenAuthentication',
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ]
}

# ------------------------------------------------------------------------ #

ROOT_URLCONF = 'project.urls'

# Configuración de autenticación
AUTH_USER_MODEL = 'users.User'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': ['templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.request', 
            ],
        },
    },
]

WSGI_APPLICATION = 'project.wsgi.application'


# Database
# https://docs.djangoproject.com/en/5.0/ref/settings/#databases

import project.database as db



_database = db.POSTGRES_HEROKU

if not SERVIDOR:
    _database = db.POSTGRES


DATABASES = _database
#DATABASES = db.POSTGRES_HEROKU



# Password validation
# https://docs.djangoproject.com/en/5.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS':{
            'min_length':8,
        }
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.0/topics/i18n/

LANGUAGE_CODE = 'es'



USE_I18N = True

# En tu settings.py (Verifica que esto esté así)
USE_TZ = True
TIME_ZONE = 'America/Guatemala' # La zona horaria correcta para Guatemala








# Configuración de Correo desde variables de entorno
EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', 587))
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True').lower() in ('true', '1', 't')
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD')
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', EMAIL_HOST_USER)

# Configuración del Bot de Telegram (token y chats desde variables de entorno)
TELEGRAM_ENABLED = os.getenv('TELEGRAM_ENABLED', 'True').lower() in ('true', '1', 't')
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
TELEGRAM_CHAT_ID = os.getenv('TELEGRAM_CHAT_ID', '')
TELEGRAM_ADMIN_CHAT_IDS = os.getenv('TELEGRAM_ADMIN_CHAT_IDS', '')
TELEGRAM_PROGRAMADOR_CHAT_IDS = os.getenv('TELEGRAM_PROGRAMADOR_CHAT_IDS', '')
TELEGRAM_COBRANZA_CHAT_IDS = os.getenv('TELEGRAM_COBRANZA_CHAT_IDS', '')
TELEGRAM_RECIBOS_CHAT_IDS = os.getenv('TELEGRAM_RECIBOS_CHAT_IDS', '')
TELEGRAM_API_BASE_URL = os.getenv('TELEGRAM_API_BASE_URL', 'https://api.telegram.org')
TELEGRAM_TIMEOUT = int(os.getenv('TELEGRAM_TIMEOUT', 10))

# Configuración de Celery


CELERY_BROKER_URL = os.getenv(
    "CELERY_BROKER_URL",
    "redis://redis:6379/0"
)

CELERY_RESULT_BACKEND = os.getenv(
    "CELERY_RESULT_BACKEND",
    "redis://redis:6379/0"
)

CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'

#CELERY_TIMEZONE = 'UTC-6'  # Asegúrate de usar la misma zona horaria que tu proyecto Django
CELERY_TIMEZONE = "America/Guatemala"
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 30 * 60

# Configuración de Celery Beat
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True

from celery.schedules import crontab

from urllib.parse import urlparse



CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": os.getenv("REDISCLOUD_URL", "redis://redis:6379/0"),
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
        }
    }
}

CELERY_BEAT_SCHEDULE = {
    'tarea-diaria-a-medianoche': {
        'task': 'apps.financings.task.cambiar_plan',
        'schedule': crontab(minute=0, hour=0),  # A las 00:00 hrs
        'options': {'time_limit': 180},
    },
}


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.0/howto/static-files/

# Configuración de archivos estáticos y medios

# settings.py

STATIC_URL = '/static/'

STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'static/'),
]

# settings.py
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')

#STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')


# Default primary key field type
# https://docs.djangoproject.com/en/5.0/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"



AWS_ACCESS_KEY_ID = os.getenv("STACKHERO_MINIO_ROOT_ACCESS_KEY")
AWS_SECRET_ACCESS_KEY = os.getenv("STACKHERO_MINIO_ROOT_SECRET_KEY")

AWS_STORAGE_BUCKET_NAME = os.getenv(
    "STACKHERO_MINIO_BUCKET_NAME",
    "asiatrip"
)

AWS_S3_ENDPOINT_URL = os.getenv(
    "STACKHERO_MINIO_ENDPOINT",
    "https://pcxl65.stackhero-network.com"
)

AWS_S3_ADDRESSING_STYLE = "path"
AWS_S3_CUSTOM_DOMAIN = (
    f"{AWS_S3_ENDPOINT_URL}/{AWS_STORAGE_BUCKET_NAME}"
)

AWS_S3_FILE_OVERWRITE = False
AWS_DEFAULT_ACL = None

DEFAULT_FILE_STORAGE = "storages.backends.s3boto3.S3Boto3Storage"

# Configuración aislada para ejecución de pruebas (`python manage.py test`)
# Evita tocar la BD de Heroku (sin permiso CREATEDB), MinIO de producción, Redis o envíos reales.
if "test" in sys.argv:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        }
    }
    DEFAULT_FILE_STORAGE = "django.core.files.storage.FileSystemStorage"
    EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    TELEGRAM_ENABLED = False
    ALLOWED_ACCESS_START_HOUR = 0
    ALLOWED_ACCESS_END_HOUR = 24
    SILENCED_SYSTEM_CHECKS = ["fields.E120"]

    # Compatibilidad con migraciones creadas en PostgreSQL con CharField sin max_length
    # (en SQLite, "varchar(%(max_length)s)" con max_length=None genera "varchar(None)").
    from django.db.models.fields import CharField as _DjangoCharField

    _orig_charfield_db_type = _DjangoCharField.db_type

    def _sqlite_safe_charfield_db_type(self, connection):
        if connection.vendor == "sqlite" and self.max_length is None:
            return "varchar"
        return _orig_charfield_db_type(self, connection)

    _DjangoCharField.db_type = _sqlite_safe_charfield_db_type
