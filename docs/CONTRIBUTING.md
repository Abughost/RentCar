# Contributing

How to make a change to RentCar and get it merged.

---

## Before you start

Read [ARCHITECTURE.md](ARCHITECTURE.md) for the layout and [CODE_REVIEW.md](CODE_REVIEW.md) for the
known defects. If what you are about to fix is already listed there, say so in the pull request and
tick it off in [ROADMAP.md](ROADMAP.md) — that keeps the two documents honest.

The roadmap is ordered deliberately. Phase 0 fixes make the project start; phase 1 closes the
security findings. Work out of order only if you know why.

## Setting up

Follow [GETTING_STARTED.md](GETTING_STARTED.md). In short:

```bash
uv sync
cp env/.env.example env/.env
docker compose up -d postgres_service redis_service minio_service
make mig && make loaddata
make admin 901001010
uv run python3 manage.py runserver
```

---

## Workflow

```bash
git switch -c feat/rental-conflict-check
# … change things …
make check
git commit -m "Reject rentals that overlap an existing booking"
git push -u origin feat/rental-conflict-check
```

Open a pull request against `main`.

### Branch names

| Prefix | For |
|---|---|
| `feat/` | New behaviour |
| `fix/` | Bug fixes |
| `refactor/` | Restructuring with no behaviour change |
| `docs/` | Documentation only |
| `chore/` | Tooling, dependencies, CI |

### Commit messages

Imperative mood, one line, describing the effect rather than the edit:

```
Reject rentals that overlap an existing booking
Move DEFAULT_FILE_STORAGE out of the REST_FRAMEWORK dict
Rename drop_of_* fields to drop_off_*
```

Not `updated views.py` or `fix`.

Reference a review finding when there is one: `Fix shared UUID default on UUIDBaseModel (#2)`.

---

## Code style

The lint gate is one command:

```bash
make check      # flake8 . && isort .
```

Both must be clean before a pull request is opened.

**flake8** — configured in `.flake8`: `E203` ignored, `max-complexity = 10`, and `migrations`,
`.venv`, `settings` excluded.

**isort** — import order is enforced. Run `isort .` to fix rather than reordering by hand.

**ruff** is a declared dependency but has no configuration yet; adding a `[tool.ruff]` section to
`pyproject.toml` is a welcome contribution.

### House conventions

Read the surrounding code first — the patterns below are already established, and consistency
matters more than personal preference.

- **Import Django fields directly.** `from django.db.models import CharField, ForeignKey`, then
  `CharField(max_length=50)`. The codebase does not use the `models.CharField` prefix form.
- **Export through `__init__.py`.** A new model or serializer goes in the matching module and is
  added to that package's `__init__.py` and `__all__`, so callers keep writing
  `from apps.models import Thing`.
- **Extend a base model.** `UUIDBaseModel` for reference data, `CreatedBaseModel` when the row's
  history matters. Never redeclare an `id` field.
- **Ownership through `HiddenField`.** `author = HiddenField(default=CurrentUserDefault())` — never
  accept an owner ID from the request body.
- **Permissions belong in `apps/permissions.py`.** Do not inline `if request.user.role == …` checks
  inside views.
- **Tag views for the schema.** `@extend_schema(tags=['Cars'])`, and `@extend_schema_view(list=…,
  retrieve=…, auth=[])` where an endpoint is public, so Swagger stops demanding a token.
- **Nested serializers are read-only** unless you have written the create/update path for them.

---

## Adding things

### A model

1. Put it in the right module under `apps/models/`, extending the appropriate base.
2. Export it from `apps/models/__init__.py` and add it to `__all__`.
3. Register a `ModelAdmin` in `apps/admin/admin.py`.
4. If the admin sidebar should list it, add it to the `model_order` map in
   `apps/admin/base_admin.py` — otherwise it lands in the wrong group.
5. `make mig`, then commit the generated migration.
6. Document it in [DATA_MODEL.md](DATA_MODEL.md).

### An endpoint

1. Serializer in the matching `apps/serializers/` module, exported from `__init__.py`.
2. View in `apps/views.py`, with explicit `permission_classes` and a `@extend_schema` tag.
3. Route in `apps/urls.py` — remember `trailing_slash=False`.
4. Set `pagination_class` if it returns a list; the global default is a no-op.
5. Document it in [API.md](API.md), including the permission and the error cases.

### A dependency

```bash
uv add <package>
```

Commit both `pyproject.toml` and `uv.lock`. Explain in the pull request why the dependency earns its
place.

### A translatable string

Wrap it in `gettext_lazy`, then:

```bash
mkdir -p locale      # the directory does not exist yet
make msg             # extract for en and uz
# … translate locale/uz/LC_MESSAGES/django.po …
make compile_msg
```

---

## Tests

`apps/tests.py` is empty — there is no suite yet. That makes new tests especially valuable, and
[ROADMAP.md](ROADMAP.md) reserves a phase for building one out.

If you add tests, put them in a `apps/tests/` package split by concern (`test_auth.py`,
`test_cars.py`, `test_rentals.py`) and run them with:

```bash
uv run python3 manage.py test
```

Highest-value targets, in order: the three-step auth flow, `IsRegisteredUser` and
`IsAdminOrReadOnly`, rental creation, and the car filters.

---

## Pull request checklist

- [ ] `make check` passes
- [ ] Migrations generated and committed if models changed
- [ ] Permissions stated explicitly on every new view
- [ ] Docs updated — see the mapping in [docs/README.md](README.md#keeping-documentation-current)
- [ ] No secrets, no `print()` debugging left behind
- [ ] Manually exercised against a running server, and the PR says how

## Review

Reviews look for: correct permissions, queries that will not fall over at scale (`select_related` /
`prefetch_related` on list endpoints), migrations that match the models, and documentation that
matches the code. Small pull requests get reviewed faster than large ones — split unrelated changes.

---

See also: [Architecture](ARCHITECTURE.md) · [Code review](CODE_REVIEW.md) · [Roadmap](ROADMAP.md)
