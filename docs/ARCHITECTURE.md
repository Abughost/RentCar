# Architecture

How the code is laid out, how a request travels through it, and why the unusual parts are the way
they are.

---

## Shape of the project

RentCar is a **single-application Django project**. Rather than splitting into `users/`, `cars/` and
`rentals/` apps, everything lives in one `apps` package whose *internals* are split by concern:

```
apps/
├── models/        base.py · users.py · cars.py · rentals.py · news.py
├── serializers/   auth.py · user.py · cars.py · rentals.py · news.py
├── admin/         admin.py · base_admin.py
├── management/    commands/
├── fixtures/      seed JSON
├── migrations/
├── views.py       every API view
├── urls.py        every API route
├── permissions.py IsAdminOrReadOnly · IsRegisteredUser · IsGetOrLocked
├── filters.py     CarPriceFilter
├── paginations.py CustomCursorPagination
├── forms.py       CarImageForm (admin dropzone widget)
└── utils.py       contact parsing · code generation · email delivery
```

Each package exposes its public names through `__init__.py`, so callers write
`from apps.models import Car` and `from apps.serializers import CarModelSerializer` regardless of
which module the class actually lives in.

`root/` holds the project glue: `settings.py`, `urls.py`, `wsgi.py`, `asgi.py`.

**Trade-off.** One app keeps imports flat and avoids circular-dependency gymnastics between users,
cars and rentals — good at this size. The cost is that `views.py` already carries every view in the
system; splitting it into `apps/views/` mirroring `models/` and `serializers/` is the natural next
step and is listed in [ROADMAP.md](ROADMAP.md).

---

## Request flow

```
Client
  │  POST /en/api/v1/cars
  ▼
root/urls.py ─ i18n_patterns strips /en/ and activates the language
  ▼
apps/urls.py ─ DefaultRouter(trailing_slash=False) → CarModelViewSet
  ▼
JWTAuthentication  (REST_FRAMEWORK.DEFAULT_AUTHENTICATION_CLASSES)
  ▼
IsAdminOrReadOnly  → GET is public; writes need is_superuser or role == 'moderator'
  ▼
CarPriceFilter + SearchFilter  → narrow the queryset
  ▼
CustomCursorPagination  → slice it
  ▼
CarModelSerializer / CarDetailModelSerializer  → shape it
  ▼
Response {next_page, previous_page, data}
```

`root/urls.py` in full:

| Path | Serves |
|---|---|
| `i18n/` | Django's `set_language` view |
| `admin/` | Django admin |
| `api/schema` | OpenAPI 3 document |
| `` (root) | Swagger UI |
| `api/v1/` | `apps.urls` |
| `ckeditor5/` | CKEditor upload endpoint |

All of it inside `i18n_patterns(...)`, plus a `static()` mapping for `MEDIA_URL`.

---

## Authentication design

The distinguishing decision: **no usernames, no email field — one `contact` column**.

`User.USERNAME_FIELD = 'contact'`, with `username` and `email` set to `None`. A contact is either a
phone number or an email address, and `apps/utils.py:find_contact_type()` decides which by trying
Django's email validator first and falling back to phone normalisation (strip non-digits, drop a
leading `998`, require at least 9 digits).

### Sign-up: three calls

```
POST /auth/send-code    contact + first_name + last_name + password
                        └─ generates a 6-digit code
                        └─ caches {code, type, first_name, last_name, password} for 360 s
                        └─ email → SMTP; phone → printed to the server console

POST /auth/verify-code  contact + code
                        └─ compares against the cached entry
                        └─ get_or_create() the User from the cached details
                        └─ returns the user payload

POST /auth/login        contact + password
                        └─ returns {access token, refresh token, id, contact, first_name, last_name}
```

Resend throttling falls out of the cache TTL: `send_code()` reads the remaining TTL through a raw
Redis connection and refuses to issue a new code while the old one is alive, answering
`"You have N seconds left"`.

⚠️ There is no SMS provider wired up. Phone codes are printed with `print()`; that is a development
convenience which must be replaced — and the `print` removed — before anything ships.

### Two-stage identity

A `User` can browse and log in. Renting requires a `UserProfile` holding licence and ID-card data.
Creating one flips `User.is_registered = True` (in `UserProfile.save()`), and `IsRegisteredUser`
gates every rental endpoint on that flag.

This keeps the sign-up funnel short — you only surrender licence details when you actually book.

### Roles

`User.UserRole` is `admin | moderator | user`, defaulting to `user`. `create_superuser` forces
`admin`.

`apps/permissions.py`:

| Class | Rule |
|---|---|
| `IsAdminOrReadOnly` | `GET` always allowed; anything else requires `is_superuser` or `role == 'moderator'` |
| `IsRegisteredUser` | Requires `is_active` **and** `is_registered`, otherwise raises `PermissionDenied('You need to register first to rent the car')` |
| `IsGetOrLocked` | An authentication class that skips JWT for `list`/`retrieve` and delegates to `JWTAuthentication` otherwise — written but not currently attached to any view |

⚠️ `IsAdminOrReadOnly` reads `request.user.role` without checking authentication first, so an
anonymous `POST` hits `AnonymousUser.role` and raises `AttributeError` → 500 instead of 401. Views
that pair it with `IsAuthenticatedOrReadOnly` are safe; those that use it alone are not. Finding
detailed in [CODE_REVIEW.md](CODE_REVIEW.md).

---

## Model layer

Two abstract bases in `apps/models/base.py`:

```python
class UUIDBaseModel(Model):          # UUID primary key, generated by Postgres
    id = UUIDField(primary_key=True, db_default=GenRandomUUID(), editable=False)

class CreatedBaseModel(UUIDBaseModel):
    created_at = DateTimeField(auto_now_add=True)
    updated_at = DateTimeField(auto_now=True)
```

`GenRandomUUID` is a `Func` wrapper around Postgres's `gen_random_uuid()`, so the **database**
mints the key. UUIDs everywhere means IDs are safe to expose publicly — no enumerable row counts —
and rows can be created client-side without a round trip.

`CreatedBaseModel` is also what makes cursor pagination work: `CustomCursorPagination` orders by
`-created_at`, which requires that column to exist on every paginated model.

Which base a model uses tells you whether its history matters: reference data (`CarBrand`,
`CarCategory`, `CarColor`, `Feature`, `UserProfile`) extends `UUIDBaseModel`; transactional data
(`Car`, `CarPrice`, `Rental`, `New`) extends `CreatedBaseModel`.

Full field reference: [DATA_MODEL.md](DATA_MODEL.md).

---

## Serializer layer

Two patterns worth naming:

**List vs detail.** `CarModelViewSet.get_serializer_class()` returns `CarModelSerializer` for
`list` and `CarDetailModelSerializer` everywhere else. The list form is deliberately thin (id,
model, daily price, deposit, km limit, features); the detail form adds the full price ladder, the
image gallery, the brand name and four similar cars from the same category.

**Implicit ownership.** `author = HiddenField(default=CurrentUserDefault())` on the car serializers
means the authenticated user is stamped onto the record without ever appearing in the request body —
a client cannot claim to be someone else. The same trick sets `UserProfile.user`.

⚠️ `NewsModelSerializer` writes `author = CurrentUserDefault()` without wrapping it in a
`HiddenField`, which does not do the same thing — news creation fails on the non-nullable `author`
column.

---

## Filtering, search and pagination

`CarPriceFilter` (`apps/filters.py`) exposes `min_price`, `max_price`, `type`, `brand_uuid`,
`model`, `fuel_type` and `is_available`.

⚠️ Three of those reference fields that do not exist on the model: price lives on the related
`CarPrice` (so the lookup must be `price__daily_price`), the category relation is named `category`
rather than `type`, and `CarBrand`'s field is `name`, not `brand_name`. `search_fields =
'brand_name', 'model'` has the same problem. Each raises `FieldError` when used. Fixes are itemised
in [CODE_REVIEW.md](CODE_REVIEW.md).

`CustomCursorPagination` returns opaque cursors rather than page numbers — stable under concurrent
inserts, which is the right choice for a catalogue that staff edit while customers browse. The
envelope is `{next_page, previous_page, data}`.

---

## Storage

Media is intended to live in MinIO through `django-minio-storage`, with buckets `local-media` and
`local-static` created automatically and presigned URLs enabled for both.

⚠️ The `DEFAULT_FILE_STORAGE` key sits inside the `REST_FRAMEWORK` dict, where Django never reads
it, so uploads currently land under `MEDIA_ROOT` on local disk. Moving it to module level (or to
`STORAGES['default']`) is what actually switches the project to object storage.

`upload_to` paths are date-sharded — `car/images/%Y/%m/%d/`, `car/icons/brand_logo/%Y/%m/%d/`,
`news/%Y/%m/%d/` — which keeps directory listings manageable as the fleet grows.

---

## Admin

`apps/admin/admin.py` registers every model. Two touches worth knowing:

- `CarAdminModel.car_image()` renders inline thumbnails in the changelist, falling back to
  `media/car/noimage.png` when a car has no photos, and `CarImageStackedInline` allows adding
  photos from the car page itself.
- `CarImageModelAdmin` pulls in Dropzone via a `Media` class and a `CarImageForm` that tags the file
  input with `class="dropzone"`, giving drag-and-drop uploads.

`apps/admin/base_admin.py` monkey-patches `AdminSite.get_app_list` to regroup the flat `apps` list
into **Users**, **Cars** and **Rentals**. It is effective but fragile: the grouping is a hard-coded
dict of model names, so a new model silently falls into the first group until the map is updated.
⚠️ `Rental` is currently mapped to `label2` (Cars) rather than `label3` (Rentals), and the module is
never imported, so the patch does not actually run.

---

## Internationalisation

`LocaleMiddleware` plus `i18n_patterns` means the active language is taken from the URL prefix:
`/en/api/v1/cars`, `/uz/api/v1/cars`. Consequences to keep in mind:

- Every client must include the prefix. An unprefixed `/api/v1/cars` will not match.
- The API is versioned twice over — by language in the prefix and by `v1` in the path.
- Jazzmin's `language_chooser` switches the admin language in place.

Model content is not translated: only interface strings are. Translating car and news content would
need `django-modeltranslation` or per-language fields.

---

## What is not here

Worth stating plainly, since a reader may expect them:

- **No frontend.** This repository is the API and the operator admin, nothing else. There is no
  project-level `templates/` directory, no `static/` source directory, no JS build and no
  server-rendered customer-facing page. The storefront is a separate codebase and consumes
  `/en/api/v1/…`. `APP_DIRS` templates and `staticfiles` remain enabled because the Django admin,
  Jazzmin, CKEditor and Swagger UI need them — see
  [CONFIGURATION.md § Templates and frontend assets](CONFIGURATION.md#templates-and-frontend-assets).
- **No task queue.** No Celery, no background workers. Email is sent synchronously inside the
  request.
- **No SMS gateway.** Phone codes are printed to the console.
- **No booking-conflict check.** Nothing stops two rentals of the same car over overlapping dates,
  and nothing computes a total price from the duration and the price ladder.
- **No tests.** `apps/tests.py` is empty.
- **No CI.** No workflow files.

Each is on [ROADMAP.md](ROADMAP.md) with a phase attached.

---

See also: [Data model](DATA_MODEL.md) · [API reference](API.md) · [Code review](CODE_REVIEW.md)
