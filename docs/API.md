# API Reference

REST API for the RentCar backend. Generated documentation is served live by the application; this
page is the narrative version — permissions, payloads, envelopes and the traps.

---

## Conventions

**Base URL**

```
http://<host>/<lang>/api/v1
```

`<lang>` is `en` or `uz`. The prefix is **mandatory** — every route is wrapped in `i18n_patterns`,
so `/api/v1/cars` does not match. Examples below use `/en`.

**No trailing slashes.** The router is created with `DefaultRouter(trailing_slash=False)`, so it is
`/cars`, not `/cars/`.

**Authentication.** JWT bearer tokens from `djangorestframework-simplejwt`:

```
Authorization: Bearer <access token>
```

Access tokens live 6 hours, refresh tokens 30 days.

**Interactive docs.**

| URL | What |
|---|---|
| `/en/` | Swagger UI |
| `/en/api/schema` | OpenAPI 3 document (YAML) |

**Response envelopes are inconsistent.** `/auth/login`, `/auth/verify-code` and any endpoint
paginated by `CustomCursorPagination` wrap their payload; everything else returns bare DRF output.
Noted per endpoint below, and tracked in [CODE_REVIEW.md](CODE_REVIEW.md).

---

## Permission classes

| Class | Rule |
|---|---|
| *(none)* | Public — no `DEFAULT_PERMISSION_CLASSES` is configured, so unlisted views are `AllowAny` |
| `IsAdminOrReadOnly` | `GET` open to everyone; other methods need `is_superuser` or `role == 'moderator'` |
| `IsAuthenticated` | Any valid token |
| `IsAuthenticatedOrReadOnly` | `GET` open; other methods need a token |
| `IsRegisteredUser` | Needs `is_active` **and** `is_registered` (i.e. a `UserProfile` exists) |

⚠️ `IsAdminOrReadOnly` touches `request.user.role` without checking for anonymity. On views where it
is the only permission class, an unauthenticated write returns **500**, not 401.

---

## Authentication

Sign-up is three calls: request a code, confirm it, then log in.

```
send-code ──► verify-code ──► login ──► (optional) register a profile
   │               │             │              │
 caches the     creates the   returns the   unlocks the
 code 360 s        User        JWT pair    rental endpoints
```

### `POST /auth/send-code`

Generates a six-digit code and caches it in Redis for 360 seconds together with the details needed
to create the account later. Public.

```json
{
  "contact": "901001010",
  "first_name": "Alijon",
  "last_name": "Valiyev",
  "password": "secret123"
}
```

`contact` may be a phone number or an email address — the server decides which by validating it as
an email first and falling back to phone normalisation (non-digits stripped, leading `998` removed,
minimum 9 digits).

**200 — code issued**

```json
{ "message": "sms code sent" }
```

**200 — still throttled** (a previous code has not expired)

```json
{ "message": "You have 254 seconds left" }
```

**400** — the contact is neither a phone nor an email, or a user with it already exists
(`{"message": "user already exist"}`).

> **Delivery.** Email contacts get an SMTP message. Phone contacts are **printed to the server
> console** — no SMS provider is integrated. Fine for development, unusable in production.

### `POST /auth/verify-code`

Confirms the code and creates the `User` from the cached details. Public.

```json
{ "contact": "901001010", "code": 123456 }
```

**201**

```json
{
  "message": "successfully login",
  "data": {
    "user": {
      "id": "a04ad434-285b-4ba3-b8ba-13011728d24e",
      "contact": "901001010",
      "first_name": "Alijon",
      "last_name": "Valiyev"
    }
  }
}
```

**400** — `{"message": "invalid or expired code"}`
**404** — no cached entry for that contact (never requested, or already expired).

Despite the message, no tokens are returned here. Call `/auth/login` next.

### `POST /auth/login`

```json
{ "contact": "901001010", "password": "secret123" }
```

**200**

```json
{
  "message": "Valid Code",
  "data": {
    "access token": "eyJhbGciOiJIUzI1NiIs…",
    "refresh token": "eyJhbGciOiJIUzI1NiIs…",
    "id": "a04ad434-285b-4ba3-b8ba-13011728d24e",
    "contact": "901001010",
    "first_name": "Alijon",
    "last_name": "Valiyev"
  }
}
```

The token keys contain a **space**, not an underscore: `data["access token"]`.

**400** — `{"datail": "Incorrect password"}` (the typo is in the source).
⚠️ An unknown contact currently *returns* a `ValidationError` object instead of raising it, so the
response is a 500 rather than a clean 400.

### `POST /auth/token/refresh`

Standard simplejwt view. Public.

```json
{ "refresh": "eyJhbGciOiJIUzI1NiIs…" }
```

**200** → `{ "access": "eyJhbGciOiJIUzI1NiIs…" }`

There is no blacklist app installed, so a refresh token cannot be revoked before it expires.

### `GET /auth/user/status`

```json
{ "login": true }
```

or, when anonymous:

```json
{ "Logout": false }
```

Note the inconsistent key casing.

### `POST /auth/register`

Creates the `UserProfile` that unlocks renting. **Requires `IsAuthenticated`.** The `user` field is
taken from the token, not from the body.

```json
{
  "first_name": "Alijon",
  "last_name": "Valiyev",
  "data_of_birth": "1998-04-12",
  "driver_licence_date_of_issue": "2019-06-01",
  "driver_licence_number": "AB1234567",
  "id_card_number": "AA1234567",
  "personal_number": "12345678901234"
}
```

**201** returns the created profile. Saving it flips `is_registered` to `True` on the user.

Field name spelled `data_of_birth` — a typo scheduled for renaming, see
[DATA_MODEL.md](DATA_MODEL.md#naming-fixes-worth-making-now).

---

## Cars

### `GET /cars`

Public. Lists cars where `is_available = True`. Paginated by `CustomCursorPagination` (5 per page).

**Query parameters**

| Parameter | Type | Meaning |
|---|---|---|
| `model` | string | Exact model match |
| `fuel_type` | `gas` \| `electric` \| `hybrid` | |
| `is_available` | boolean | |
| `min_price` | number | Lower bound on price |
| `max_price` | number | Upper bound on price |
| `type` | string | Category name, case-insensitive contains |
| `brand_uuid` | string | Brand name, case-insensitive contains (the name is misleading) |
| `search` | string | Free-text over brand and model |
| `page_size` | int | Override the page size |
| `cursor` | string | Opaque pagination cursor |

⚠️ `min_price`, `max_price`, `type`, `brand_uuid` and `search` all reference fields that do not
exist on the model and raise `FieldError` (HTTP 500) when used. `model`, `fuel_type` and
`is_available` work. Fixes in [CODE_REVIEW.md](CODE_REVIEW.md).

**200**

```json
{
  "next_page": "http://localhost:8000/en/api/v1/cars?cursor=cD0yMDI1LTEwLTE4",
  "previous_page": null,
  "data": [
    {
      "id": "12d6aa16-b6d1-4c99-8053-dd163bc03bc9",
      "model": "K5 G515",
      "daily_price": 1200000,
      "deposit": 1200000,
      "limit_km": 300,
      "features": [
        {
          "name": "Air conditioning",
          "description": "Climate control",
          "icon": "http://localhost:8000/media/car/icons/features/2025/10/15/a_c_logo.webp"
        }
      ]
    }
  ]
}
```

### `GET /cars/{id}`

Public. Returns the detail serializer: brand name, the full price ladder, features, the image
gallery and up to four similar cars from the same category.

```json
{
  "id": "12d6aa16-b6d1-4c99-8053-dd163bc03bc9",
  "model": "K5 G515",
  "brand": "Kia",
  "prices": [
    {
      "daily_price": 1200000,
      "one_to_three_day": 1150000,
      "three_to_seven_day": 1100000,
      "seven_to_half_month": 1000000,
      "half_to_one_month": 900000
    }
  ],
  "features": [ { "name": "Air conditioning", "description": "Climate control", "icon": "…" } ],
  "images": [ { "image": "http://localhost:8000/media/car/images/2025/11/22/kia_main.jpeg" } ],
  "similar_cars": [ { "id": "…", "model": "Malibu 2", "daily_price": 900000, "…": "…" } ]
}
```

### `POST /cars` · `PUT|PATCH /cars/{id}` · `DELETE /cars/{id}`

`IsAdminOrReadOnly` — superusers and moderators only. `author` is taken from the token.

```json
{
  "model": "K5 G515",
  "brand": "673393d3-dcaf-4bcc-868f-26925211b88d",
  "category": "7031c303-8be0-4189-aa25-01492f72d539",
  "color": "45669231-bce0-48db-a18b-39cb4a2930b8",
  "year": "2022-10-01",
  "deposit": 1200000,
  "limit_km": 300,
  "fuel_type": "gas",
  "transmission_type": "automatic",
  "is_available": true
}
```

⚠️ Both car serializers declare nested `features`, `prices` and `images` without `read_only=True`,
so DRF refuses to write them — creating a car through the API fails until the nested fields are
marked read-only and a separate write path is added.

---

## Brands and categories

`{name}` in the paths below is the brand or category **name**, not its UUID.

| Method | Path | Permission |
|---|---|---|
| `GET` | `/cars/brand` | Public |
| `POST` | `/cars/brand` | Authenticated + superuser/moderator |
| `PUT` `PATCH` | `/cars/brand/{name}` | Authenticated + superuser/moderator |
| `DELETE` | `/cars/brand/{name}` | Authenticated + superuser/moderator |
| `GET` | `/cars/category` | Public |
| `POST` | `/cars/category` | Authenticated + superuser/moderator |
| `PUT` `PATCH` | `/cars/category/{name}` | Authenticated + superuser/moderator |
| `DELETE` | `/cars/category/{name}` | Authenticated + superuser/moderator |

**Brand** — `id`, `name`, `logo` (multipart for the logo).
**Category** — `id`, `name`.

Neither `name` is unique in the database, so a duplicate makes the by-name routes ambiguous. These
lists are not paginated.

---

## Rentals

### `POST /user/rentals`

`IsRegisteredUser`. The booking is attached to the caller's `UserProfile`.

```json
{
  "car": "12d6aa16-b6d1-4c99-8053-dd163bc03bc9",
  "pick_up_location": "Tashkent, Chilanzar",
  "pick_up_data_time": "2026-08-01T10:00:00Z",
  "drop_of_location": "Tashkent, Yunusabad",
  "drop_of_data_time": "2026-08-05T10:00:00Z",
  "payment_method": "card"
}
```

**201** returns the rental, `user` excluded.

**403** if the caller has no profile:
`{"detail": "You need to register first to rent the car"}`

No validation is performed: drop-off may precede pick-up, dates may be in the past, the car may
already be booked for those dates, and no total price is computed. There is no `status` field.

### `GET /user/rentals`

`IsRegisteredUser`. Intended to list the caller's bookings.

⚠️ The queryset filters `user=self.request.user`, but `Rental.user` points at `UserProfile`. The
comparison never matches, so **this endpoint always returns an empty list.**

### `GET /user/rentals/{id}` · `DELETE /user/rentals/{id}`

`IsRegisteredUser` + `IsAdminOrReadOnly`.

⚠️ **IDOR.** The queryset is unfiltered, so any registered user can read any other customer's
booking by UUID — pick-up and drop-off locations, times and payment method. Do not expose this
endpoint publicly until it is scoped to the caller.

### `GET /rentals/history`

`IsRegisteredUser` + `IsAdminOrReadOnly`.

⚠️ Returns **every rental in the database**, unpaginated, to any registered user. Same finding as
above, at greater scale.

---

## News

| Method | Path | Permission |
|---|---|---|
| `GET` | `/news` | Public |
| `GET` | `/news/{id}` | Public |
| `POST` | `/news` | Superuser/moderator |
| `PUT` `PATCH` | `/news/{id}` | Superuser/moderator |
| `DELETE` | `/news/{id}` | Superuser/moderator |

```json
{
  "id": "3f4b…",
  "title": "New fleet arrivals",
  "description": "<p>Rich text from CKEditor 5.</p>",
  "image": "http://localhost:8000/media/news/2025/11/01/news1.jpg"
}
```

⚠️ `NewsModelSerializer` sets `author = CurrentUserDefault()` without wrapping it in a
`HiddenField`, so the author is never populated and `POST /news` fails on the non-nullable column.
Not paginated.

---

## Pagination

Only `GET /cars` is paginated. `DEFAULT_PAGINATION_CLASS` is set to `CursorPagination` but
`PAGE_SIZE` is never configured, and `CursorPagination` silently disables itself when the page size
is falsy — so every other list endpoint returns unbounded results.

Where pagination applies, the envelope is:

```json
{
  "next_page": "…?cursor=cD0yMDI1LTEwLTE4KzE2JTNBMjU",
  "previous_page": null,
  "data": []
}
```

Cursors are opaque and ordered by `-created_at`. Follow `next_page` rather than constructing
cursors yourself.

---

## Errors

| Status | When |
|---|---|
| `400` | Serializer validation failed. Body is DRF's `{field: [messages]}`, or a custom `{"message": "…"}` |
| `401` | Missing, malformed or expired token |
| `403` | Authenticated but not permitted — e.g. renting without a profile |
| `404` | No such object, or no cached verification code |
| `500` | Anonymous write against an `IsAdminOrReadOnly`-only view, a broken filter, or login with an unknown contact |

Error shapes are not uniform: some views return DRF defaults, others hand-written `{"message": …}`
or `{"detail": …}` bodies, and one misspells the key as `datail`. A client should treat the status
code as authoritative and the body as best-effort.

---

## Endpoint summary

| Method | Path | Auth | Notes |
|---|---|---|---|
| `POST` | `/auth/send-code` | — | Issues a 6-digit code, 360 s TTL |
| `POST` | `/auth/verify-code` | — | Creates the user |
| `POST` | `/auth/login` | — | Returns the JWT pair |
| `POST` | `/auth/token/refresh` | — | Refreshes the access token |
| `GET` | `/auth/user/status` | — | Login state |
| `POST` | `/auth/register` | token | Creates the `UserProfile` |
| `GET` | `/cars` | — | Paginated, filterable, searchable |
| `POST` | `/cars` | admin/mod | ⚠️ blocked by nested writable fields |
| `GET` | `/cars/{id}` | — | Detail + similar cars |
| `PUT` `PATCH` `DELETE` | `/cars/{id}` | admin/mod | |
| `GET` `POST` | `/cars/brand` | — / admin/mod | |
| `PUT` `PATCH` `DELETE` | `/cars/brand/{name}` | admin/mod | Looked up by name |
| `GET` `POST` | `/cars/category` | — / admin/mod | |
| `PUT` `PATCH` `DELETE` | `/cars/category/{name}` | admin/mod | Looked up by name |
| `GET` `POST` | `/user/rentals` | registered | ⚠️ `GET` always empty |
| `GET` `DELETE` | `/user/rentals/{id}` | registered | ⚠️ IDOR |
| `GET` | `/rentals/history` | registered | ⚠️ returns all users' rentals |
| `GET` | `/news` | — | |
| `POST` | `/news` | admin/mod | ⚠️ author never set |
| `GET` `PUT` `PATCH` `DELETE` | `/news/{id}` | — / admin/mod | |

---

See also: [Data model](DATA_MODEL.md) · [Architecture](ARCHITECTURE.md) · [Code review](CODE_REVIEW.md)
