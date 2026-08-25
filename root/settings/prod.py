"""Production settings.

Everything here is either a hardening step `manage.py check --deploy` asks for, or a guard
against a misconfiguration that would otherwise only surface once the site is public. As with
dev and local, every value comes from .env — this module only adds the code-level differences
that a boolean in .env cannot express: fail-fast checks, WhiteNoise, and a JSON-only API.
"""

from django.core.exceptions import ImproperlyConfigured

from .local import *  # noqa: F401,F403

# Fail at boot rather than serve traffic with a broken or copy-pasted configuration. A
# missing SECRET_KEY silently becomes None; the dev key ships in .env.example and has a
# habit of being carried into production.
if not SECRET_KEY:  # noqa: F405
    raise ImproperlyConfigured('SECRET_KEY must be set in production.')
if SECRET_KEY.startswith('django-insecure-'):  # noqa: F405
    raise ImproperlyConfigured(
        'SECRET_KEY is still the auto-generated development key. Generate a new one: '
        'python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"'
    )
if not ALLOWED_HOSTS:  # noqa: F405
    raise ImproperlyConfigured('ALLOWED_HOSTS must be set in production.')
if OTP_DEBUG_PRINT:  # noqa: F405
    raise ImproperlyConfigured(
        'OTP_DEBUG_PRINT prints verification codes to the log instead of e-mailing them. '
        'It must be off in production.'
    )

# ---------------------------------------------------------------- transport security
# The app sits behind a TLS-terminating proxy, so it has to be told that a forwarded
# request was originally HTTPS — without this, SECURE_SSL_REDIRECT loops forever.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = env_bool('SECURE_SSL_REDIRECT', True)  # noqa: F405

# Start HSTS low (a day) and raise it once the certificate renewal story is proven; the
# header is hard to walk back, because browsers cache it for its full duration.
SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', 86400))  # noqa: F405
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False  # the SPA has to read the token to echo it back
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'

CSRF_TRUSTED_ORIGINS = env_list('CSRF_TRUSTED_ORIGINS')  # noqa: F405

# ---------------------------------------------------------------- ops
ADMINS = [
    tuple(part.strip() for part in entry.split(':', 1))
    for entry in os.getenv('ADMINS', '').split(',')  # noqa: F405
    if ':' in entry
]
SERVER_EMAIL = os.getenv('SERVER_EMAIL', EMAIL_HOST_USER)  # noqa: F405

# Hashed, compressed filenames so static assets can be cached forever.
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}

# WhiteNoise serves collected static files straight from the app, so the deployment does not
# need a second web server just for /static.
MIDDLEWARE = list(MIDDLEWARE)  # noqa: F405
MIDDLEWARE.insert(
    MIDDLEWARE.index('django.middleware.security.SecurityMiddleware') + 1,
    'whitenoise.middleware.WhiteNoiseMiddleware',
)

# The browsable API is a debugging tool; production speaks JSON only.
REST_FRAMEWORK = {  # noqa: F405
    **REST_FRAMEWORK,  # noqa: F405
    'DEFAULT_RENDERER_CLASSES': ('rest_framework.renderers.JSONRenderer',),
}
