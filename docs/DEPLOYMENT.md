# Deployment

The container topology as it exists today, what it is missing for production, and the checklist to
close that gap.

---

## Compose topology

`docker-compose.yaml` defines four services on the default compose network:

```
                      ┌──────────────────┐
   :8000 ─────────────► backend_service  │  Django + uv, built from ./Dockerfile
                      └────────┬─────────┘
                               │
        ┌──────────────────────┼──────────────────────┐
        ▼                      ▼                      ▼
┌───────────────┐      ┌───────────────┐      ┌────────────────┐
│postgres_service│      │ redis_service │      │ minio_service  │
│ postgres:alpine│      │ redis:alpine  │      │ minio/minio    │
│ :5432          │      │ :6379         │      │ :9000 / :9001  │
│ vol: pg_data   │      │ (no volume)   │      │ vol: minio-data│
└───────────────┘      └───────────────┘      └────────────────┘
```

| Service | Image | Ports (host:container) | Volume |
|---|---|---|---|
| `backend_service` | built from `./Dockerfile` | `${FORWARD_APP_PORT:-8000}:8000` | `.:/app` (bind mount) |
| `postgres_service` | `postgres:alpine` | `127.0.0.1:${FORWARD_DB_PORT:-5452}:5432` | `pg_data` |
| `redis_service` | `redis:alpine` | `127.0.0.1:${FORWARD_REDIS_PORT:-6379}:6379` | — |
| `minio_service` | `minio/minio:latest` | `127.0.0.1:${FORWARD_MINIO_PORT:-9000}:9000`, `127.0.0.1:${FORWARD_MINIO_CONSOLE_PORT:-9001}:9001` | `minio-data` |

See [§ Host ports](#host-ports) below for what each `FORWARD_*_PORT` variable defaults to and how to
override it.

`backend_service`, `postgres_service` and `minio_service` all read the single project `.env` through
`env_file:` — Postgres and MinIO for their own credentials, the backend for everything else.
`redis_service` needs none.

### Host ports

Every port the stack publishes is overridable, sourced from the same `.env` via Compose's own
`${VAR:-default}` substitution (a separate mechanism from `env_file:`, which only injects variables
into the container itself):

| Variable | Default | Publishes |
|---|---|---|
| `FORWARD_APP_PORT` | `8000` | `backend_service`, on all interfaces |
| `FORWARD_DB_PORT` | `5452` | `postgres_service`, bound to `127.0.0.1` only |
| `FORWARD_REDIS_PORT` | `6379` | `redis_service`, bound to `127.0.0.1` only |
| `FORWARD_MINIO_PORT` | `9000` | `minio_service` API, bound to `127.0.0.1` only |
| `FORWARD_MINIO_CONSOLE_PORT` | `9001` | `minio_service` console, bound to `127.0.0.1` only |

Everything but the app is loopback-only: host tools (`psql`, a GUI client, the MinIO console) can
still reach them, but they are never exposed beyond the machine running Compose.

> ⚠️ The rest of this section describes an older image (Python 3.13, `runserver`, a `.:/app` bind
> mount). The Dockerfile has moved on; treat the file itself as the source of truth until this is
> rewritten.

### Three things the stack needs that are not obvious

**`POSTGRES_DB`, not `POSTGRES_NAME`.** The postgres image only knows `POSTGRES_DB`, and so does the
compose healthcheck. Django reads the same key, so there is exactly one name for the database and
nothing to keep in sync. Under the old `POSTGRES_NAME` the image quietly created a database called
`postgres` instead of `rent_car`, and `pg_isready -d` ran with no argument and never went healthy.

**`btree_gist` must exist before `migrate` runs.** `Rental.Meta` declares an `ExclusionConstraint`
mixing `('car', '=')` — a uuid — with a range overlap, and PostgreSQL cannot build the backing GiST
index over a uuid without that extension. `docker/postgres/initdb/01-btree-gist.sql` installs it,
mounted at `/docker-entrypoint-initdb.d`, into both `POSTGRES_DB` and `template1` — the latter so
Django's `test_<name>` database inherits it and `manage.py test` works too. It is not a Django
migration on purpose: migrations are gitignored and every clone regenerates `0001_initial`, so the
operation would be lost for the next person.

initdb scripts run **only** against an empty `pg_data` volume. On an existing volume, once:

```bash
docker compose exec postgres_service psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c 'CREATE EXTENSION IF NOT EXISTS btree_gist'
docker compose exec postgres_service psql -U "$POSTGRES_USER" -d template1        -c 'CREATE EXTENSION IF NOT EXISTS btree_gist'
```

**The healthcheck sends `X-Forwarded-Proto: https`.** `prod.py` sets `SECURE_SSL_REDIRECT=True`, so
a plain HTTP probe is 301'd to `https://127.0.0.1:8000`, which nothing serves — gunicorn speaks HTTP
and TLS terminates at the proxy in front. The header is exactly what that proxy sends
(`SECURE_PROXY_SSL_HEADER`), so the probe identifies itself the same way instead of the redirect
being switched off.

### Rebuilding

`build: .` does **not** rebuild on `docker compose up`. A stack started after a code change happily
runs a months-old image — the symptom is 404s on endpoints that plainly exist in the source. Use
`docker compose up -d --build`.

Because migrations are gitignored and baked in by `COPY ./ /app`, run `make mig` (or at least
`makemigrations`) **before** building, or the image carries a migration older than the models and
`migrate` applies a schema that no longer matches them.

---

## The image

```dockerfile
FROM ghcr.io/astral-sh/uv:python3.13-alpine
WORKDIR /app
COPY ./ /app
RUN uv sync
RUN chmod +x /app/entrypoint.sh
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uv", "run", "python3", "manage.py", "runserver", "0:8000"]
```

A single-stage Alpine image with `uv` preinstalled. `uv sync` installs from `uv.lock`, so builds are
reproducible.

Two notes: the base image is Python **3.13** while `pyproject.toml` requires `>=3.12` — fine, but
pin deliberately rather than by accident. And `COPY ./ /app` runs before `uv sync`, so any source
change invalidates the dependency layer; copying `pyproject.toml` and `uv.lock` first would make
rebuilds much faster.

## The entrypoint

```sh
set -e
uv run python3 manage.py makemigrations --noinput
uv run python3 manage.py migrate --noinput
uv run python3 manage.py collectstatic --noinput
exec "$@"
```

⚠️ Running `makemigrations` at container start is unsafe: migrations get generated from whatever
code the image happens to contain, differ between replicas, and are lost when the container dies.
Migrations belong in version control. Delete that line and let `migrate` apply committed migrations
only.

⚠️ There is no wait-for-dependency step. `depends_on` waits for the container to *start*, not for
Postgres to accept connections, so a cold start can fail on the first `migrate`. Add a healthcheck
with `condition: service_healthy`, or retry in the entrypoint.

---

## Running it

```bash
cp .env.example .env    # fill in the values, including DJANGO_SETTINGS_MODULE
docker compose up --build
```

| Endpoint | URL |
|---|---|
| API / Swagger | <http://localhost:8000/en/> |
| Admin | <http://localhost:8000/en/admin/> |
| MinIO console | <http://localhost:9001> |

Inside compose, hostnames are service names — `POSTGRES_HOST=postgres_service`,
`REDIS_HOST=redis_service`, `MINIO_HOST=minio_service`. Full variable reference in
[CONFIGURATION.md](CONFIGURATION.md).

Common operations:

```bash
docker compose logs -f backend_service
docker compose exec backend_service uv run python3 manage.py createsuperuser --contact 901001010
docker compose exec backend_service uv run python3 manage.py loaddata \
  carbrand carcategory carcolor carfeature carprice cars feature
docker compose exec postgres_service psql -U postgres -d rent_car
docker compose down          # keep volumes
docker compose down -v       # drop the database and the object store
```

---

## What stands between this and production

The compose file is a **development** environment. Three gaps matter most. (`DEBUG` and
`ALLOWED_HOSTS` used to be a fourth — both are env-driven in `root/settings/local.py` now, and
`prod.py` refuses to boot with an empty `ALLOWED_HOSTS`, so that gap is closed.)

### 1. The dev server

`CMD` ends in `manage.py runserver`, which is single-threaded, auto-reloading and explicitly not for
production use. Replace it with Gunicorn:

```dockerfile
CMD ["uv", "run", "gunicorn", "root.wsgi:application", \
     "--bind", "0.0.0.0:8000", "--workers", "4", "--timeout", "60"]
```

Add `gunicorn` to `pyproject.toml` and re-lock with `uv lock`.

### 2. The source bind mount

```yaml
volumes:
  - .:/app
```

This mounts your working tree over the image, which is what you want while developing and exactly
what you do not want in production — the running code stops being the code you built and tested.
Drop it from the production compose file.

### 3. No reverse proxy

Nothing terminates TLS, serves static files or buffers slow clients. Put Nginx (or Caddy, or a
managed load balancer) in front, serving `STATIC_ROOT` directly and proxying the rest.

---

## Production checklist

**Security**

- [ ] `SECRET_KEY` from the environment, unique per deployment
- [ ] `DEBUG=False`
- [ ] `ALLOWED_HOSTS` limited to real host names
- [ ] `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` enabled
- [ ] `SECURE_HSTS_SECONDS` set
- [x] MinIO credentials read from the environment — `root/settings/local.py` now builds
      `MINIO_STORAGE_ENDPOINT`/`ACCESS_KEY`/`SECRET_KEY` from `os.getenv(...)`
- [ ] The old MinIO keys rotated, since a literal access key and secret key were briefly committed
      to git history
- [ ] The JWTs pasted into the tracked `TODO` file deleted, and `SECRET_KEY` rotated so tokens signed
      with the old key stop verifying
- [x] `.env` absent from the image and from version control — `.gitignore` and `.dockerignore`
      both already exclude it, and only `.env.example` is tracked. Keep it that way.
- [ ] The IDOR findings on `/user/rentals/{id}` and `/rentals/history` fixed — see [CODE_REVIEW.md](CODE_REVIEW.md)
- [ ] `python manage.py check --deploy` clean

**Application**

- [ ] Migrations committed to version control; `makemigrations` removed from the entrypoint
- [ ] Gunicorn (or uvicorn) instead of `runserver`
- [ ] `PAGE_SIZE` configured so list endpoints are bounded
- [ ] `DEFAULT_FILE_STORAGE` moved out of the `REST_FRAMEWORK` dict so uploads reach MinIO
- [ ] A real SMS provider replacing the `print()` in `apps/utils.py`
- [ ] `EMAIL_HOST` / `EMAIL_PORT` corrected (`smtp.gmail.com`, `587`)
- [ ] `SPECTACULAR_SETTINGS` title and description filled in
- [ ] Jazzmin rebranded from the "Library" demo configuration

**Infrastructure**

- [ ] TLS terminated at a reverse proxy
- [ ] Static files served by the proxy or a CDN, not by Django
- [ ] Postgres backups scheduled and a restore actually tested
- [ ] MinIO bucket lifecycle and replication configured
- [ ] Redis persistence decided — codes are ephemeral, but an empty cache means every in-flight
      sign-up fails
- [ ] Healthchecks on every service, and `depends_on: condition: service_healthy`
- [ ] Log aggregation and error tracking (Sentry is on the project's own TODO)
- [ ] Resource limits set on each container

**Before the first deploy**

- [ ] Everything in [ROADMAP.md § Phase 0 and Phase 1](ROADMAP.md) — the app does not currently start

---

## Scaling notes

- **The app is stateless once storage is fixed.** With media in MinIO and sessions in the database,
  `backend_service` scales horizontally behind a load balancer. It is not stateless while
  `DEFAULT_FILE_STORAGE` is misplaced and uploads land on a container-local disk.
- **Redis is a hard dependency of sign-up.** Verification codes live only there; losing it does not
  degrade the service, it breaks registration.
- **Cursor pagination scales.** `-created_at` ordering with an index on that column stays fast
  regardless of table size — unlike offset pagination.
- **Add indexes before the fleet grows.** `Car.is_available`, `Car.category`, `Car.brand`,
  `Rental.car` and `Rental.user` are all filtered on and none is indexed today.

---

See also: [Configuration](CONFIGURATION.md) · [Getting started](GETTING_STARTED.md) · [Roadmap](ROADMAP.md)
