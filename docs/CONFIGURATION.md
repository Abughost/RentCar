# Configuration

Every knob in the project: environment variables, then the settings blocks that read them.

---

## How settings are loaded

`root/settings.py` calls `load_dotenv('env/.env')` at import time, so:

- the path is **relative to the working directory**, which means you must run `manage.py` from the
  repository root;
- the file lives at `env/.env`, and `env/.env.example` is the template;
- Docker Compose instead injects `env/.env.prod` through `env_file:`, so a containerised run needs
  that second file.

Anything already exported in the shell wins over the file.

---

## Environment variables

### Core

| Variable | Required | Example | Notes |
|---|---|---|---|
| `SECRET_KEY` | ✅ | `django-insecure-…` | Django's signing key. Generate one per environment; never reuse the example value. |

⚠️ `DEBUG` is hard-coded to `True` and `ALLOWED_HOSTS` to `['*']` in `root/settings.py`. Both must
become environment-driven before any public deployment — see
[CODE_REVIEW.md](CODE_REVIEW.md) and [DEPLOYMENT.md](DEPLOYMENT.md#production-checklist).

### Bootstrap admin account

| Variable | Required | Example | Notes |
|---|---|---|---|
| `ADMIN_USERNAME` | ✅ | `admin` | Becomes `User.contact` (the login field) **and** `User.username`. May be a plain handle, a phone number or an e-mail. |
| `ADMIN_PASSWORD` | ✅ | a strong password | Checked against `AUTH_PASSWORD_VALIDATORS`; a weak one warns but does not block startup. |

`manage.py seed_admin` provisions this account. It runs automatically on every boot — from
`entrypoint.sh` under docker compose, and from the `run` target in the Makefile natively — and is
idempotent, so running it again is always safe.

What it guarantees:

| | |
|---|---|
| `is_superuser`, `is_staff`, `is_active` | `True` — re-asserted on every run if they have drifted |
| `role` | `admin` |
| `is_registered` | `True`, so `IsRegisteredUser` admits it without the e-mail verification customers walk |
| `username` | set to the raw `ADMIN_USERNAME`, so login works with either it or the normalised `contact` |
| `UserProfile` | a placeholder licence profile, because `Rental.user` is a FK to `UserProfile` and the booking endpoint refuses to create one without it. Pass `--no-profile` to skip. |

**Permissions.** "Always every permission" is carried by `is_superuser`, not by a list of granted
rows: Django's `ModelBackend` short-circuits `has_perm` for a superuser, so the account also covers
models and permissions that do not exist yet. An explicit grant list would go stale the next time
someone adds a model. `seed_admin` verifies the short-circuit at the end of each run and fails with
a `CommandError` if the account cannot resolve every registered permission.

**Passwords are not rotated.** After the account exists, `seed_admin` never touches its password —
an operator who changes it in the admin will not get it silently reset by the next deploy. Pass
`--update-password` to force it back to `ADMIN_PASSWORD`.

### PostgreSQL

| Variable | Required | Example (native) | Example (compose) |
|---|---|---|---|
| `POSTGRES_NAME` | ✅ | `rent_car` | `rent_car` |
| `POSTGRES_USER` | ✅ | `postgres` | `postgres` |
| `POSTGRES_PASSWORD` | ✅ | `1` | `1` |
| `POSTGRES_HOST` | ✅ | `localhost` | `postgres_service` |
| `POSTGRES_PORT` | ✅ | `5432` | `5432` |

The compose file starts Postgres with `POSTGRES_PASSWORD=1` and no explicit database name, so the
default database is `postgres`; create `rent_car` yourself or point `POSTGRES_NAME` at `postgres`.

### Redis

| Variable | Required | Example (native) | Example (compose) |
|---|---|---|---|
| `REDIS_HOST` | ✅ | `localhost` | `redis_service` |
| `REDIS_PORT` | ✅ | `6379` | `6379` |

These two are composed into `redis://{REDIS_HOST}:{REDIS_PORT}` for `CACHES['default']`. The cache
is not optional: one-time verification codes live there, so `/auth/send-code` fails without it.

### MinIO

| Variable | Used today | Example |
|---|---|---|
| `MINIO_USER` | ⚠️ no | `minioadmin` |
| `MINIO_PASSWORD` | ⚠️ no | `minioadmin` |
| `MINIO_NAME` | ⚠️ no | `media` |
| `MINIO_HOST` | ⚠️ no | `localhost` |
| `MINIO_PORT` | ⚠️ no | `9000` |

⚠️ `root/settings.py:133-135` hard-codes the endpoint **and a literal access key and secret key**
(the values are in the file; they are not repeated here on purpose):

```python
MINIO_STORAGE_ENDPOINT = 'localhost:9000'
MINIO_STORAGE_ACCESS_KEY = '<literal — replace with os.getenv>'
MINIO_STORAGE_SECRET_KEY = '<literal — replace with os.getenv>'
```

The variables above are read by the MinIO container (through `env_file`) but never by Django, which
is why the literals are there. The fix is to replace all three with `os.getenv(...)` calls and
rotate the MinIO keys — anything committed to git must be treated as public. Committed credentials
are a security finding, not a style one; see [CODE_REVIEW.md](CODE_REVIEW.md) § 11.

### Email

| Variable | Required | Example |
|---|---|---|
| `EMAIL_HOST_USER` | for email codes | `you@example.com` |
| `EMAIL_HOST_PASSWORD` | for email codes | an app password, not your account password |

⚠️ The static half of the SMTP configuration is wrong as committed:

```python
EMAIL_HOST = 'smtp.google.com'   # should be smtp.gmail.com
EMAIL_PORT = 578                 # should be 587 for TLS
```

Development is unaffected: with `OTP_DEBUG_PRINT` on (see below) the code is printed to the server
console rather than sent anywhere, so no working SMTP account is needed to walk the sign-up flow.

### Sign-up verification

Every limit in the OTP flow is env-driven so it can be retuned without a code change. Durations are
in seconds.

| Variable | Required | Default | What it controls |
|---|---|---|---|
| `OTP_CODE_TIMEOUT` | no | `360` | How long a sent code stays valid in Redis |
| `OTP_RESEND_TIMEOUT` | no | `120` | Wait before another code may be requested for the same address |
| `OTP_MAX_ATTEMPTS` | no | `3` | Wrong codes allowed before the address is locked out |
| `OTP_LOCKOUT_TIMEOUT` | no | `300` | How long that lockout lasts |
| `OTP_DEBUG_PRINT` | no | `DEBUG` | Print the code to the console instead of emailing it |

Keep `OTP_RESEND_TIMEOUT` at or below `OTP_CODE_TIMEOUT`, or a customer whose code has expired
can be left unable to ask for a new one.

`OTP_DEBUG_PRINT` follows `DEBUG` unless set explicitly. **Turn it off in production** — leaving it
on writes every verification code to the server log.

The flow uses four Redis keys per address, all under a `login:` prefix: the pending sign-up, the
wrong-code counter, the lockout marker and the resend throttle. A correct code deletes all four.
The counter deliberately outlives the code, so requesting a fresh one cannot clear a lockout.

---

## Settings reference

### Applications

`jazzmin` is listed **before** `django.contrib.admin` — that ordering is required for the admin
theme to take effect. Third-party additions: `drf_spectacular`, `rest_framework_simplejwt`,
`django_filters`, `django_ckeditor_5`. The project's own code is the single `apps` application.

⚠️ `rest_framework` itself is not in `INSTALLED_APPS`. DRF works without it for JSON responses, but
the browsable API templates and DRF's own static files will not resolve.

### Database

```python
DATABASES = {'default': {'ENGINE': 'django.db.backends.postgresql_psycopg2', …}}
```

PostgreSQL only. `apps/models/base.py` uses `db_default=GenRandomUUID()`, a Postgres function.

### Authentication

```python
AUTH_USER_MODEL = 'apps.User'
```

The user model replaces `username`/`email` with a single unique `contact` field
(`USERNAME_FIELD = 'contact'`). See [DATA_MODEL.md § User](DATA_MODEL.md#user).

Password hashing prefers Argon2:

```python
PASSWORD_HASHERS = ['…Argon2PasswordHasher', '…PBKDF2PasswordHasher', …]
```

### JWT

```python
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=360),   # 6 hours
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
}
```

Long-lived by design for a mobile client. There is no token blacklist app installed, so a refresh
token cannot be revoked before it expires — worth adding
(`rest_framework_simplejwt.token_blacklist`) before launch.

### REST framework

```python
REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_AUTHENTICATION_CLASSES': ('…simplejwt.authentication.JWTAuthentication',),
    'DEFAULT_FILTER_BACKENDS': ['django_filters.rest_framework.DjangoFilterBackend'],
    'DEFAULT_FILE_STORAGE': 'minio_storage.storage.MinioMediaStorage',
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.CursorPagination',
}
```

Two things to know:

- ⚠️ `DEFAULT_FILE_STORAGE` is a **Django** setting, not a DRF one. Inside `REST_FRAMEWORK` it is
  ignored, so uploads currently land on the local filesystem instead of MinIO. Move it to the module
  level (or to `STORAGES['default']` on Django 5).
- The global pagination class is the plain `CursorPagination` with no `page_size`, which raises on
  any paginated list that does not override it. `CarModelViewSet` sets
  `pagination_class = CustomCursorPagination`; other list endpoints do not.

### Pagination

`apps/paginations.py`:

| Attribute | Value |
|---|---|
| `page_size` | `5` |
| `page_size_query_param` | `page_size` |
| `ordering` | `-created_at` |

The response envelope is `{"next_page": …, "previous_page": …, "data": [...]}`.

### OpenAPI

```python
SPECTACULAR_SETTINGS = {
    'TITLE': 'Your Project API',
    'DESCRIPTION': 'Your project description',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'COMPONENT_SPLIT_REQUEST': True,
    'SWAGGER_UI_SETTINGS': {'defaultModelsExpandDepth': -1},
}
```

⚠️ `TITLE` and `DESCRIPTION` are still the placeholders; set them to something real, since they are
the first thing an API consumer sees.

`SWAGGER_UI_CUSTOMIZE_CSS` used to point at `/static/css/swagger_dark.css`, a file that was never in
the repository. It was removed when the project-level frontend assets were stripped — see
[§ Templates and frontend assets](#templates-and-frontend-assets).

### Internationalisation

```python
LANGUAGE_CODE = 'en'
LANGUAGES = [('en', 'English'), ('uz', 'Uzbek')]
LOCALE_PATHS = [BASE_DIR / 'locale']
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True
```

`LocaleMiddleware` is installed and `root/urls.py` wraps everything in `i18n_patterns`, so language
prefixes are mandatory on every URL. The `locale/` directory does not exist yet — create it before
`make msg`.

### Static and media

| Setting | Value |
|---|---|
| `STATIC_URL` | `static/` |
| `STATIC_ROOT` | `<BASE_DIR>/static` |
| `MEDIA_URL` | `media/` |
| `MEDIA_ROOT` | `<BASE_DIR>/media` |

`root/urls.py` appends `static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)`
unconditionally — fine while `DEBUG=True`, ineffective in production, where a real web server or the
object store must serve media.

`STATIC_ROOT` is a `collectstatic` output directory, not a source directory — the repository has no
`static/` folder to serve from. See below.

### Templates and frontend assets

**This project is backend-only.** The customer-facing site is a separate codebase; nothing here
renders a page for an end user.

```python
TEMPLATES = [{'BACKEND': '…DjangoTemplates', 'DIRS': [], 'APP_DIRS': True, …}]
```

`DIRS` is empty: there is no project-level `templates/` directory and none should be added. A
template committed here is a sign that frontend work has leaked into the backend repository.

`APP_DIRS` stays `True` — it is load-bearing. Four installed applications ship their own templates
and stop working without it:

| App | Renders |
|---|---|
| `django.contrib.admin` | The entire admin |
| `jazzmin` | The admin theme that overrides it |
| `django_ckeditor_5` | The rich-text widget in the admin |
| `drf_spectacular` | The Swagger UI page at `/en/` |

For the same reason `django.contrib.staticfiles`, `sessions` and `messages` stay installed, and
`STATIC_URL`/`STATIC_ROOT` stay configured. They serve the admin and Swagger — the project's own
operator tooling — not a public frontend. Removing them breaks both.

**The one remaining frontend dependency** is in `apps/admin/admin.py`: `CarImageModelAdmin.Media`
pulls Dropzone 5.9.3 from cdnjs and references `css/custom_uploader.css` and `custom_uploader.js`,
neither of which exists in the repository, so both 404 today. It backs the drag-and-drop car-image
uploader in the admin (`TODO` item 19). It is admin tooling rather than frontend, so it was kept —
but the CDN links make the admin depend on a third-party host at page load, and the two missing
files should either be written into a `static/` source directory or dropped from the `Media` class.

### Cache

```python
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.redis.RedisCache',
                      'LOCATION': f'redis://{REDIS_HOST}:{REDIS_PORT}'}}
```

Used for verification codes (TTL 360 s, set in `apps/utils.py`) and available for general caching.
`send_code()` also opens its own raw `Redis.from_url(...)` connection to read the remaining TTL,
which is why the key it inspects carries the `:1:` version prefix Django adds.

### Admin theme

`JAZZMIN_SETTINGS` configures the admin skin: horizontal-tab change forms, a language chooser and a
custom sidebar. ⚠️ It is still the upstream demo configuration — the titles say "Library", the logo
points at `books/img/logo.png`, and `topmenu_links` references a non-existent `books` app. Replace
those before showing the admin to anyone.

`apps/admin/base_admin.py` monkey-patches `AdminSite.get_app_list` to regroup models into **Users**,
**Cars** and **Rentals** instead of the flat `apps` group.

### CKEditor 5

`CKEDITOR_5_CONFIGS` defines three toolbars (`default`, `extends`, `list`) with a custom colour
palette, and `CKEDITOR_5_FILE_UPLOAD_PERMISSION = "staff"` restricts in-editor uploads to staff
users. Used by `New.description` and `Reviews.comment`.

---

## Configuration checklist for a new environment

- [ ] `SECRET_KEY` generated fresh and kept out of version control
- [ ] `DEBUG` driven by an environment variable and `False` outside development
- [ ] `ALLOWED_HOSTS` narrowed to the real host names
- [ ] Postgres credentials point at a database that exists
- [ ] Redis reachable — verification codes depend on it
- [ ] MinIO endpoint and credentials read from the environment, not hard-coded
- [ ] `EMAIL_HOST` / `EMAIL_PORT` corrected if email sign-up is enabled
- [ ] `SPECTACULAR_SETTINGS['TITLE']` and `DESCRIPTION` filled in
- [ ] `JAZZMIN_SETTINGS` rebranded away from the "Library" demo
- [ ] `locale/` created if translations are used

---

See also: [Getting started](GETTING_STARTED.md) · [Deployment](DEPLOYMENT.md) · [Code review](CODE_REVIEW.md)
