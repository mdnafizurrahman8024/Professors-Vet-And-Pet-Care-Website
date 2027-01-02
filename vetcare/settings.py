"""
Django Production-Ready Settings for Professor's Vet & Pet Care
"""

from pathlib import Path
import os
from importlib.util import find_spec
import sys
import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env if present
load_dotenv(BASE_DIR / '.env')

# Security Settings
SECRET_KEY = os.environ.get(
    'SECRET_KEY', 
    'django-insecure-04nujh7cucgmkq_#p0=w8m!i4u7(!!e!$#f7e-k-92plt)(qk%'
)

DEBUG = os.environ.get('DEBUG', 'False').lower() in ('true', '1', 'yes', 't')

# Local dev helpers: the launcher scripts set DJANGO_PORT so whatever port we
# end up on is always trusted (no "Bad Request (400)" / CSRF 403 surprises).
LOCAL_PORT = os.environ.get('DJANGO_PORT', '8000').strip() or '8000'

# Dynamic Allowed Hosts
allowed_hosts_str = os.environ.get('ALLOWED_HOSTS', '*')
if allowed_hosts_str.strip() == '*':
    ALLOWED_HOSTS = ['*']
else:
    ALLOWED_HOSTS = [h.strip() for h in allowed_hosts_str.split(',') if h.strip()]

# CSRF Trusted Origins for Cloud Hosting (Render, Railway, PythonAnywhere, Localhost)
csrf_origins_str = os.environ.get('CSRF_TRUSTED_ORIGINS', '')
if csrf_origins_str:
    CSRF_TRUSTED_ORIGINS = [o.strip() for o in csrf_origins_str.split(',') if o.strip()]
else:
    CSRF_TRUSTED_ORIGINS = [
        'https://*.onrender.com',
        'https://*.up.railway.app',
        'https://*.pythonanywhere.com',
        'http://localhost:8000',
        'http://127.0.0.1:8000',
        'http://localhost:8001',
        'http://127.0.0.1:8001',
        'http://localhost:{}'.format(LOCAL_PORT),
        'http://127.0.0.1:{}'.format(LOCAL_PORT),
    ]

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'whitenoise.runserver_nostatic',
    'django.contrib.staticfiles',
    
    'rest_framework',
    'rest_framework.authtoken',

    # Custom apps
    'accounts',
    'core',
    'appointments',
    'gallery',
    'shop',
    'news',
    'community',
    'inbox',
    'results',
    'ledger',
    'api',
    'manage_panel',
]

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['rest_framework.authentication.TokenAuthentication'],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer'],
    'EXCEPTION_HANDLER': 'api.errors.handler',
    'DEFAULT_THROTTLE_RATES': {'login': '10/min', 'submit': '20/hour', 'lookup': '30/min', 'community': '60/min', 'code': '8/hour', 'inbox': '120/min'},
}

AUTH_USER_MODEL = 'accounts.CustomUser'

if 'test' in sys.argv:  # slow password hashing would only slow the tests down
    PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']

MIDDLEWARE = [
    'core.middleware.OurPage',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware', # WhiteNoise Static Middleware
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'core.middleware.PrivatePages',
    'core.middleware.OneClinicPerPage',
    'core.middleware.DailyReminders',
    'core.middleware.Language',
]

ROOT_URLCONF = 'vetcare.urls'
# The code from Google Search Console that shows who owns the site. It is public, every visitor can read it in the page.
GOOGLE_SITE_VERIFICATION = os.environ.get('GOOGLE_SITE_VERIFICATION', 'mnYR3A4SbyCoYJBTx4wei1viPMOM96-4srgzLoeTKVk')
CSRF_FAILURE_VIEW = 'core.expired.page_expired'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.media',
                'django.template.context_processors.static',
                'core.context_processors.global_context',
                'shop.context_processors.cart_context',
                'inbox.context.unread',
            ],
        },
    },
]

WSGI_APPLICATION = 'vetcare.wsgi.application'

# Database Configuration (Supports SQLite locally and PostgreSQL via DATABASE_URL on Cloud)
database_url = os.environ.get('DATABASE_URL')
if not database_url:
    database_url = f"sqlite:///{BASE_DIR / 'db.sqlite3'}"

DATABASES = {
    'default': dj_database_url.config(
        default=database_url,
        conn_max_age=600,
        conn_health_checks=True,
    )
}
# Supabase's connection pooler does not support server-side cursors.
DATABASES['default']['DISABLE_SERVER_SIDE_CURSORS'] = True
if DEBUG and 'postgresql' in DATABASES['default']['ENGINE'] and find_spec('psycopg_pool'):
    # runserver forgets its connection after every page, and a new one to Supabase takes seconds. These stay open.
    DATABASES['default']['CONN_MAX_AGE'] = 0
    DATABASES['default'].setdefault('OPTIONS', {})['pool'] = {'min_size': 2, 'max_size': 6, 'timeout': 30}

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {
            'min_length': 6,
        }
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# One backend only, so its limit on wrong passwords covers every login form.
AUTHENTICATION_BACKENDS = ['accounts.backends.EmailOrPhoneBackend']

# Only these emails can open /admin/, /admin/ and the admin section of the app.
ADMIN_EMAILS = [e.strip().lower() for e in os.environ.get('ADMIN_EMAILS', '').split(',') if e.strip()] or [
    'professorsvetandpetcare@gmail.com']

LANGUAGE_CODE = 'en-us'
LANGUAGES = [
    ('en', 'English'),
    ('bn', 'বাংলা'),
]
LOCALE_PATHS = [
    BASE_DIR / 'locale',
]

TIME_ZONE = 'Asia/Dhaka'

USE_I18N = True

USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Only include the project static dir if it exists, so `manage.py runserver`
# never dies with "Directory ... does not exist" after a fresh clone/reset.
STATICFILES_DIRS = []
if (BASE_DIR / 'static').is_dir():
    STATICFILES_DIRS.append(BASE_DIR / 'static')

# Uploaded files. Locally they are saved on disk. On a host such as Render the disk is
# wiped on every deploy, so set the SUPABASE_S3_* values to keep them in Supabase Storage.
SUPABASE_URL = os.environ.get('SUPABASE_URL', '').strip().rstrip('/')
SUPABASE_S3_ACCESS_KEY = os.environ.get('SUPABASE_S3_ACCESS_KEY', '').strip()
SUPABASE_S3_SECRET_KEY = os.environ.get('SUPABASE_S3_SECRET_KEY', '').strip()
USE_SUPABASE_STORAGE = bool(SUPABASE_URL and SUPABASE_S3_ACCESS_KEY and SUPABASE_S3_SECRET_KEY)


def _supabase_bucket(name, public):
    options = {
        'bucket_name': name,
        'endpoint_url': f'{SUPABASE_URL}/storage/v1/s3',
        'region_name': os.environ.get('SUPABASE_S3_REGION', 'ap-southeast-1').strip(),
        'access_key': SUPABASE_S3_ACCESS_KEY,
        'secret_key': SUPABASE_S3_SECRET_KEY,
        'addressing_style': 'path',
        'signature_version': 's3v4',
        'file_overwrite': False,
        'default_acl': None,
        'querystring_auth': not public,
        'querystring_expire': 600,
    }
    if public:
        host = SUPABASE_URL.split('://', 1)[-1]
        options['custom_domain'] = f'{host}/storage/v1/object/public/{name}'
    return {'BACKEND': 'storages.backends.s3.S3Storage', 'OPTIONS': options}


# WhiteNoise Storage for Fast, Cached, Compressed Static Files in Production
STORAGES = {
    "default": _supabase_bucket('media', public=True) if USE_SUPABASE_STORAGE else {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    # Prescriptions and payment screenshots: never public, staff only.
    "private": _supabase_bucket('private', public=False) if USE_SUPABASE_STORAGE else {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": BASE_DIR / 'private_media', "base_url": '/admin/files/'},
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

if 'test' in sys.argv:  # tests keep their files in memory, never in the clinic's storage or on this disk
    USE_SUPABASE_STORAGE = False
    STORAGES['default'] = {'BACKEND': 'django.core.files.storage.InMemoryStorage'}
    STORAGES['private'] = {'BACKEND': 'django.core.files.storage.InMemoryStorage', 'OPTIONS': {'base_url': '/admin/files/'}}

# Media files (User avatars, surgery pictures, prescription uploads)
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
MEDIA_ROOT.mkdir(parents=True, exist_ok=True)

# Production Security Enhancements (Engaged automatically when DEBUG=False)
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = 'DENY'
    # Render, Railway and similar hosts end HTTPS in front of the app.
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# YouTube refuses to play embedded videos when the page hides where it came from.
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
# The Google sign-in window must be able to hand its answer back to the page.
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin-allow-popups'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'home'
LOGOUT_REDIRECT_URL = 'home'

# "Continue with Google". The buttons stay hidden until this is set. It is not a secret.
GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '').strip()

# Phone notifications (Firebase, free). The whole JSON of a service account, as one line, or the path of
# that file on your own computer. It is a secret: never commit it.
FIREBASE_SERVICE_ACCOUNT = os.environ.get('FIREBASE_SERVICE_ACCOUNT', '').strip()
if FIREBASE_SERVICE_ACCOUNT and not FIREBASE_SERVICE_ACCOUNT.startswith('{'):
    _file = Path(FIREBASE_SERVICE_ACCOUNT)
    FIREBASE_SERVICE_ACCOUNT = _file.read_text(encoding='utf-8') if _file.is_file() else ''

# Reminders go out once a day, started by the first visitor after eight in the morning.
DAILY_REMINDERS = 'test' not in sys.argv

# Alerts for the clinic, answers for customers and one-time codes go out by email.
# Without EMAIL_HOST nothing is sent, and code log-in stays hidden.
EMAIL_TIMEOUT = 15
EMAIL_IN_BACKGROUND = 'test' not in sys.argv
EMAIL_HOST = os.environ.get('EMAIL_HOST', '').strip()
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = True
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', EMAIL_HOST_USER or 'webmaster@localhost')
EMAIL_BACKEND = 'django.core.mail.backends.{}.EmailBackend'.format('smtp' if EMAIL_HOST else 'console')

# Local development: plain HTTP, so secure cookies must stay OFF for
# http://127.0.0.1:<port> to log in and submit forms correctly.
if DEBUG:
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False
