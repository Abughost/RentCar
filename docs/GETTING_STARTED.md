# Getting Started

How to get RentCar running on your machine — with Docker, or natively with `uv`.

---

## Prerequisites

| Tool | Version | Needed for |
|---|---|---|
| [Docker](https://docs.docker.com/get-docker/) + Compose | v2 | The containerised path |
| [Python](https://www.python.org/) | 3.12 or newer | The native path |
| [uv](https://docs.astral.sh/uv/getting-started/install<br/>ation/) | latest | Dependency management (the project ships a `uv.lock`) |
| PostgreSQL | 14+ | Database (native path only) |
| Redis | 6+ | Cache and one-time codes (native path only) |
| MinIO | latest | Media storage (native path only) |
| `make` | any | The shortcut targets in the `Makefile` |

The project depends on PostgreSQL specifically — `apps/models/base.py` generates primary keys with
the Postgres function `gen_random_uuid()`, so SQLite is not a supported fallback.

---

## Option A — Docker Compose

The compose file brings up four services: the Django app, PostgreSQL, Redis and MinIO.

```bash
git clone https://github.com/Abughost/RentCar.git
cd RentCar
```

Create the environment file the compose file expects — a single `.env`, shared by every path
(native and Docker alike):

```bash
cp .env.example .env
```

Edit it and set at minimum:

```dotenv
DJANGO_SETTINGS_MODULE=root.settings.dev

SECRET_KEY=<a long random string>

POSTGRES_DB=rent_car
POSTGRES_USER=postgres
POSTGRES_PASSWORD=1          # must match POSTGRES_PASSWORD in docker-compose.yaml
POSTGRES_HOST=postgres_service
POSTGRES_PORT=5432

REDIS_HOST=redis_service
REDIS_PORT=6379

MINIO_USER=minioadmin
MINIO_PASSWORD=minioadmin
MINIO_HOST=minio_service
MINIO_PORT=9000
```

Host names are the **compose service names**, not `localhost` — containers talk to each other over
the compose network. See [CONFIGURATION.md](CONFIGURATION.md) for the full variable list.

Then:

```bash
docker compose up --build
```

`entrypoint.sh` runs `makemigrations`, `migrate` and `collectstatic` on every start, then hands
over to `manage.py runserver 0:8000`.

| Service | URL |
|---|---|
| API + Swagger | <http://localhost:8000/en/> |
| Django admin | <http://localhost:8000/en/admin/> |
| MinIO console | <http://localhost:9001> |
| PostgreSQL | `localhost:5452` |
| Redis | `localhost:6379` |

Those host ports come from `FORWARD_APP_PORT`, `FORWARD_MINIO_CONSOLE_PORT`, `FORWARD_DB_PORT` and
friends in `.env` (defaults shown above) — see [Deployment § Host ports](DEPLOYMENT.md#host-ports)
if you need to change them, e.g. because something else on your machine already uses `5432`.

Seed data and create a superuser inside the running container:

```bash
docker compose exec backend_service uv run python3 manage.py loaddata \
  carbrand carcategory carcolor carfeature carprice cars feature
docker compose exec backend_service uv run python3 manage.py createsuperuser --contact 901001010
```

---

## Option B — Native, with uv

### 1. Install dependencies

```bash
uv sync
```

This creates `.venv/` from `uv.lock`. Prefix commands with `uv run`, or activate the venv with
`source .venv/bin/activate`.

### 2. Start the backing services

The quickest route is to borrow them from compose:

```bash
docker compose up -d postgres_service redis_service minio_service
```

Then create the database:

```bash
docker compose exec postgres_service psql -U postgres -c "CREATE DATABASE rent_car;"
```

### 3. Configure the environment

Settings are read from `.env` on the native path too (`root/settings/local.py` calls
`load_dotenv(BASE_DIR / '.env')`, and `manage.py` defaults `DJANGO_SETTINGS_MODULE` to
`root.settings.local` if it is not set):

```bash
cp .env.example .env
```

With services on localhost:

```dotenv
DJANGO_SETTINGS_MODULE=root.settings.local

SECRET_KEY=<a long random string>

POSTGRES_DB=rent_car
POSTGRES_USER=postgres
POSTGRES_PASSWORD=1
POSTGRES_HOST=localhost
POSTGRES_PORT=5452                # FORWARD_DB_PORT's default — Postgres is only reachable on the
                                   # host via that forwarded port, not the container's internal 5432

REDIS_HOST=localhost
REDIS_PORT=6379

MINIO_USER=minioadmin
MINIO_PASSWORD=minioadmin
MINIO_NAME=media
MINIO_HOST=localhost
MINIO_PORT=9000

EMAIL_HOST_USER='you@example.com'
EMAIL_HOST_PASSWORD='app-password'
```

`root/settings/local.py` builds `MINIO_STORAGE_ENDPOINT` from `MINIO_HOST`/`MINIO_PORT` and reads
`MINIO_STORAGE_ACCESS_KEY`/`MINIO_STORAGE_SECRET_KEY` from `MINIO_USER`/`MINIO_PASSWORD` above, so
matching your MinIO instance to these variables is enough. See
[CONFIGURATION.md](CONFIGURATION.md#minio).

### 4. Migrate

```bash
make mig
```

which is:

```bash
python3 manage.py makemigrations
python3 manage.py migrate
```

`apps/migrations/` currently contains only `__init__.py` — the first run generates the initial
migration. Read [ROADMAP.md § Phase 0](ROADMAP.md) before committing it; several field renames are
free now and expensive afterwards.

### 5. Seed the catalogue

```bash
make loaddata
```

Loads, in dependency order: `carbrand`, `carcategory`, `carcolor`, `carfeature`, `carprice`,
`cars`, `feature`. The matching images are already in `media/`.

### 6. Create a superuser

The login field is `contact`, not a username:

```bash
make admin 901001010
# or
python3 manage.py createsuperuser --contact 901001010
```

### 7. Run

```bash
uv run python3 manage.py runserver
```

Open <http://127.0.0.1:8000/en/> for Swagger UI.

---

## First API call

Sign-up is a three-step flow. The details are in [API.md](API.md#authentication); the short version:

```bash
# 1 — request a code (in development it is printed to the server console)
curl -X POST http://127.0.0.1:8000/en/api/v1/auth/send-code \
  -H 'Content-Type: application/json' \
  -d '{"contact":"901001010","first_name":"Alijon","last_name":"Valiyev","password":"secret123"}'

# 2 — confirm it; this creates the user
curl -X POST http://127.0.0.1:8000/en/api/v1/auth/verify-code \
  -H 'Content-Type: application/json' \
  -d '{"contact":"901001010","code":123456}'

# 3 — log in and collect the JWT pair
curl -X POST http://127.0.0.1:8000/en/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"contact":"901001010","password":"secret123"}'
```

Then call a protected endpoint:

```bash
curl http://127.0.0.1:8000/en/api/v1/user/rentals \
  -H "Authorization: Bearer <access token>"
```

Browsing the catalogue needs no token at all:

```bash
curl 'http://127.0.0.1:8000/en/api/v1/cars?fuel_type=gas&page_size=5'
```

---

## Useful `make` targets

| Target | Does |
|---|---|
| `make mig` | `makemigrations` + `migrate` |
| `make loaddata` | Load every fixture in the right order |
| `make admin <contact>` | Create a superuser with that contact as the login |
| `make msg` | Extract translation messages for `uz` and `en` |
| `make compile_msg` | Compile `.po` files to `.mo` |
| `make dbshell` | `psql` into the Postgres container |
| `make check` | `flake8 .` then `isort .` |

---

## Troubleshooting

**`IndentationError` / `SyntaxError` on start.**
`apps/models/base.py` contains a stray character (`class Meta:D`). It is finding #1 in
[CODE_REVIEW.md](CODE_REVIEW.md) and step 0.1 in [ROADMAP.md](ROADMAP.md). Fix it before anything
else — every module imports models, so nothing runs until it is gone.

**Rows share the same UUID / `IntegrityError` on the second insert.**
The base model passes `default=uuid.uuid4()` (called once at import) instead of `default=uuid.uuid4`
(callable). Same file, finding #2.

**`django.db.utils.OperationalError: could not connect to server`.**
Postgres is not up, or `POSTGRES_HOST` is wrong for your path — `localhost` natively,
`postgres_service` inside compose.

**`redis.exceptions.ConnectionError` when requesting a code.**
Redis is down or `REDIS_HOST`/`REDIS_PORT` are unset. Codes are stored in the Redis-backed cache,
so `/auth/send-code` cannot work without it.

**Uploads fail with a MinIO error.**
Check the console at <http://localhost:9001> and confirm the credentials match
`MINIO_USER`/`MINIO_PASSWORD` in your `.env`. Buckets `local-media` and `local-static` are created
automatically.

**`make compile_msg` complains about a missing `locale` directory.**
`LOCALE_PATHS` points at `BASE_DIR/locale`, which does not exist yet. Create it with
`mkdir locale` before running `make msg`.

**No language prefix.**
`/api/v1/cars` returns a redirect or a 404 — use `/en/api/v1/cars`. All routes sit inside
`i18n_patterns`.

---

Next: [Configuration](CONFIGURATION.md) · [Architecture](ARCHITECTURE.md) · [API reference](API.md)
