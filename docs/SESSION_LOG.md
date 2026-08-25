# Session log & project history

Moved out of `CLAUDE.md` on 2026-08-13 so it stops loading into every session. `CLAUDE.md` keeps
what a session needs on turn one; this file keeps the history behind it. Read it when you need to
know *why* something is the way it is.

Local-only, like `CLAUDE.md` — gitignored, never committed.

---

## Where we came from

| Period | What happened |
|---|---|
| **2025-10-02** | Initial commit. Django skeleton. |
| **Oct 2025** | Models, custom user with `contact` login, permissions, serializers split into a package, login flow, pagination. |
| **Nov 2025** | Features, media, fixtures, car author field, register check. Two merge commits from a second remote (`origin1/main`) — the remote setup was briefly unclear, now just `origin`. |
| **2025-12-20** | `e33e3c0` "add readme file" — an aspirational README describing Celery, SQLite, Telegram and double-booking logic, none of which was ever built. |
| **2026-07-28** | *(session 1)* Full code review → `docs/CODE_REVIEW.md`. Phased fix plan → `docs/ROADMAP.md`. |
| **2026-07-28** | *(session 2)* README rewritten to describe what actually exists; 7-document `docs/` package written. Committed as `4282ef7`. Then a privacy pass: redacted credentials that had been quoted into the docs, flagged the JWTs sitting in the tracked `TODO` file. |
| **2026-07-28** | *(sessions 3–4)* `CLAUDE.md` written; frontend removed and the backend-only boundary drawn. |
| **2026-08-13** | *(sessions 5–6)* Application code moves again: P0 blockers fixed, first local migration generated. |

---

## Session log

### 2026-07-28 — session 1: audit
Reviewed the entire repository. Produced `docs/CODE_REVIEW.md` (46 findings across 4 severities,
each with file, line and fix) and `docs/ROADMAP.md` (7 phases with verification gates).

The key judgement call: the roadmap pulls the field renames from the review's step 36 up into Phase
0, because no migration is committed yet and renames are free until one is. That ordering is the
whole reason the roadmap exists as a separate document from the review.

### 2026-07-28 — session 2: documentation
Rewrote `README.md` — the previous one advertised Celery, SQLite, Telegram notifications, ReDoc and
double-booking prevention, none of which exists. Wrote the `docs/` package: index, getting started,
configuration, architecture, data model, API reference, deployment, contributing.

Deliberate choice: the docs describe what the code **does**, not what it was meant to do, with ⚠️
markers pointing into the review wherever behaviour is broken. A reader integrating against this API
needs to know that `/user/rentals` always returns empty and that most car filters raise a 500 — that
belongs in the API reference, not only in an audit nobody reads.

Then a privacy pass at the user's request. Found and fixed: the MinIO access/secret key literal from
`root/settings.py` had been quoted verbatim into the docs — now replaced with a pointer to the file,
plus a rotate instruction. Found and flagged (pre-existing, in tracked files): real JWT access and
refresh tokens in `TODO`, and the hard-coded MinIO credentials themselves. Confirmed clean:
`env/.env` untracked and covered by both `.gitignore` and `.dockerignore`, `.idea/` untracked, no
personal paths or emails anywhere in the docs.

User committed README + 7 docs as `4282ef7`, leaving `CODE_REVIEW.md` and `ROADMAP.md` untracked.

### 2026-07-28 — session 3: this file
Wrote `CLAUDE.md` so sessions stop starting from zero.

### 2026-07-28 — session 4: frontend removal
The user drew the boundary: this repo is backend-only, the storefront lives in its own project.

Removed `templates/` — one file, `admin/login.html`, which extended the admin login with jQuery +
inputmask from two CDNs to render the phone field as `+998(99) 999-99-99` and strip it back to digits
on submit. Safe to delete: Django's `AdminAuthenticationForm` names its field `username` regardless
of `USERNAME_FIELD`, so `ModelBackend.get_by_natural_key` still resolves it to `contact`. The only
loss is the input mask — admin login now takes the raw `901001010`.

Then `TEMPLATES['DIRS'] → []` and dropped `SWAGGER_UI_CUSTOMIZE_CSS`, which pointed at
`/static/css/swagger_dark.css`, a file that never existed.

**Where I drew the line, and why:** the Django admin is server-rendered HTML, so a literal reading of
"remove all frontend" would delete it — along with Jazzmin, CKEditor and `staticfiles`. That is
plainly not the intent: the user's own `TODO` items 8, 15, 17 and 19 are all admin features. So
"frontend" here means *the customer-facing site*, and the admin is operator tooling that stays.

For the same reason I kept the Dropzone uploader in `CarImageModelAdmin.Media` + `apps/forms.py`
(`TODO` item 19 asks for it), while noting in `docs/CONFIGURATION.md` that it loads Dropzone from
cdnjs and references two local files that do not exist. Flagged to the user rather than removed.

The user also gitignored `CLAUDE.md`, `docs/CODE_REVIEW.md` and `docs/ROADMAP.md` this session —
working documents, local only.

### between sessions 4 and 5 — undated code work
Not logged as it happened; reconstructed on 2026-08-13 from the working tree. Someone (commits
`0e70d62`, `55d1b21`, `a04fd0f` — "make project re-run", "add admin user") fixed the two P0 blockers
that had frozen the project: the `class Meta:D` typo in `apps/models/base.py` and the
`default=uuid.uuid4()` call, which is now the callable `uuid.uuid4` alongside a
`db_default=GenRandomUUID()`. `make mig` was run, producing `apps/migrations/0001_initial.py`. The
Phase 0 field renames were **not** done first — see the note in `CLAUDE.md` about what that costs.

### 2026-08-13 — session 5: CORS boot failure
`runserver` died on `SystemCheckError: (corsheaders.E013) Origin 'localhost:3000' in
CORS_ALLOWED_ORIGINS is missing scheme or netloc`. Cause: `env/.env` line 30 held
`CORS_ALLOWED_ORIGINS='localhost:3000'` — dotenv strips the quotes, leaving a bare `host:port`, and
django-cors-headers requires a full origin. Fixed to `http://localhost:3000`; `manage.py check` now
passes with no issues. One-line env fix, no code change.

### 2026-08-13 — session 6: /doctor — Claude Code setup audit
Ran the setup health check. Install is clean (single native `2.1.229`, latest, on PATH, all config
files parse, no plugins, no hooks, no agent definitions). Actions taken:

- **`CLAUDE.md` corrected.** Its headline claim — "⛔ The app does not start" — was false: both P0
  blockers had been fixed in the undated work above, and `manage.py check` passes. Three other stale
  facts fixed with it (see the session-5/6 entries and the file's *Current state*).
- **Migration status clarified.** `.gitignore:86` ignores `**/migrations/**`, so migrations are
  *never* committed by design. "No migration has ever been committed" is therefore permanent, not a
  passing phase — but `apps/migrations/0001_initial.py` now exists locally and has been applied, so
  the renames now cost a local DB reset rather than nothing.
- **History moved here** from `CLAUDE.md`, saving ~1.1k tokens of context in every session.
- Removed the unused `auto-accept` skill and disabled the unused `idea` MCP server (0 uses in 50
  sessions); made `auto` the default permission mode.

### 2026-08-19 — session 7: the compose stack starts end to end
`docker compose up` failed with `dependency failed to start: container rentcar-postgres_service-1 is
unhealthy`, even though the Postgres log clearly said "database system is ready to accept
connections". Peeling that back turned up **six** independent faults stacked on top of each other —
each one hidden by the one in front of it. All six are now fixed and the whole stack reports
healthy.

1. **`POSTGRES_DB` was set nowhere.** It appeared exactly once in the repository — inside the
   healthcheck. The env files called the database `POSTGRES_NAME`. So `pg_isready -U postgres -d`
   ran with no argument to `-d` and exited 3 forever, *and* the postgres image, seeing no
   `POSTGRES_DB`, created a database named after the user instead of `rent_car`. Fixed by renaming
   `POSTGRES_NAME` → `POSTGRES_DB` everywhere (`root/settings/local.py`, both env files,
   `.env.example`, docs) rather than adding a second variable: the image cannot be taught another
   name, so the one name it knows is the one everything else should use.
2. **The image was 11 days stale.** `build: .` does not rebuild on `up`. The running container was
   built 2026-08-05 and predated the views refactor, so `/en/api/v1/health` 404'd although
   `apps/urls.py:18` defines it. `/app/apps/views/` did not exist in the container at all.
3. **`adduser -D -H appuser`.** `-H` means "no home directory", but every entrypoint line is
   `uv run`, and uv initialises a cache under `$HOME` at startup. The container crash-looped on
   `Failed to initialize cache at /home/appuser/.cache/uv: Permission denied` before reaching
   Django. Never noticed because the stale image predated `USER appuser`. The Dockerfile now creates
   the home directory, and creates `media/`+`static/` so fresh named volumes inherit appuser
   ownership instead of root's.
4. **The baked migration was from Jul 28; the models are from Aug 17.** `username` is a field on
   `User` and appeared zero times in `0001_initial`. Migrations are gitignored and `COPY ./ /app`
   bakes in whatever is lying around, while the entrypoint deliberately runs only `migrate`.
   Regenerated with `makemigrations`. **Anyone building this image must regenerate migrations
   first** — now written down in `DEPLOYMENT.md`.
5. **`btree_gist` was missing.** `Rental.Meta`'s `ExclusionConstraint` mixes `('car', '=')` — a uuid
   — with a range overlap, which PostgreSQL cannot index under GiST without the extension:
   `data type uuid has no default operator class for access method "gist"`. Straight from
   `a0f6664`, written and never once run against a live database. Installed via
   `docker/postgres/initdb/01-btree-gist.sql` into both `POSTGRES_DB` **and** `template1`, the
   latter so Django's test database inherits it. Deliberately *not* a Django migration: migrations
   are gitignored and every clone regenerates `0001_initial`, so a `BtreeGistExtension()` operation
   would silently vanish for the next person and they would hit this exact wall.
6. **`ALLOWED_HOSTS` was absent from `env/.env.prod`,** which predates the guard in `prod.py:27`.
   `root/wsgi.py` defaults to `root.settings.prod`, so every gunicorn worker died on
   `ImproperlyConfigured` while `migrate` and `seed_admin` sailed through — those run under
   `manage.py`, which defaults to `local`. A genuinely confusing split worth remembering.

And one last thing that was not a bug: with the app finally serving, the healthcheck got a `301`.
`prod.py` sets `SECURE_SSL_REDIRECT=True`, so plain HTTP is redirected to `https://127.0.0.1:8000`,
which nothing serves. Rather than switch the redirect off — weakening a real production control to
satisfy a probe — the healthcheck now sends `X-Forwarded-Proto: https`, exactly what the reverse
proxy in front of it will send, matching `SECURE_PROXY_SSL_HEADER`. Correct with or without a proxy.

**Verified, not assumed:** all four services report healthy; `GET /en/api/v1/health` returns 200 with
`{"status":"ok","database":"ok","cache":"ok"}`; `apps_user.username` and the
`rental_no_overlapping_booking` constraint both exist in the database; 78/78 tests pass.

Two things deliberately left alone. `flake8` fails on `apps/tests/test_rental_race.py:64` (127 chars
> 120) — pre-existing, in `HEAD`, untouched by this session, so `make check` is still red. And
`DEPLOYMENT.md`'s "The image" section describes an image that no longer exists (Python 3.13,
`runserver`, a `.:/app` bind mount); a warning now points at the Dockerfile as the source of truth,
but the section still needs rewriting.
