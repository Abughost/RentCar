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

| Service | Image | Ports | Volume |
|---|---|---|---|
| `backend_service` | built from `./Dockerfile` | `8000:8000` | `.:/app` (bind mount) |
| `postgres_service` | `postgres:alpine` | `5432:5432` | `pg_data` |
| `redis_service` | `redis:alpine` | `6379:6379` | — |
| `minio_service` | `minio/minio:latest` | `9000:9000`, `9001:9001` | `minio-data` |

`backend_service` reads `env/.env.prod` through `env_file:`, and `minio_service` reads the same file
for its root credentials.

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
cp env/.env.example env/.env.prod    # fill in the values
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

The compose file is a **development** environment. Four gaps matter most.

### 1. The dev server

`CMD` ends in `manage.py runserver`, which is single-threaded, auto-reloading and explicitly not for
production use. Replace it with Gunicorn:

```dockerfile
CMD ["uv", "run", "gunicorn", "root.wsgi:application", \
     "--bind", "0.0.0.0:8000", "--workers", "4", "--timeout", "60"]
```

Add `gunicorn` to `pyproject.toml` and re-lock with `uv lock`.

### 2. `DEBUG = True`

Hard-coded in `root/settings.py`, alongside `ALLOWED_HOSTS = ['*']`. In production this leaks
tracebacks, settings and SQL to anyone who triggers an error. Both must come from the environment:

```python
DEBUG = os.getenv('DEBUG', 'False') == 'True'
ALLOWED_HOSTS = os.getenv('ALLOWED_HOSTS', '').split(',')
```

### 3. The source bind mount

```yaml
volumes:
  - .:/app
```

This mounts your working tree over the image, which is what you want while developing and exactly
what you do not want in production — the running code stops being the code you built and tested.
Drop it from the production compose file.

### 4. No reverse proxy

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
- [ ] MinIO credentials read from the environment, not hard-coded in `settings.py` — and the old
      keys rotated, since they are in git history
- [ ] The JWTs pasted into the tracked `TODO` file deleted, and `SECRET_KEY` rotated so tokens signed
      with the old key stop verifying
- [x] `env/.env*` absent from the image and from version control — `.gitignore` and `.dockerignore`
      both already exclude them, and only `env/.env.example` is tracked. Keep it that way.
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
