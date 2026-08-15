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

**Response envelopes are inconsistent.** Any endpoint paginated by `CustomCursorPagination` wraps
its payload; everything else returns bare DRF output. `/auth/login` and `/auth/verify-code` now
share one flat `{access, refresh, user}` shape.
Noted per endpoint below, and tracked in [CODE_REVIEW.md](CODE_REVIEW.md).

---

## Permission classes

| Class | Rule |
|---|---|
| *(none)* | Public — no `DEFAULT_PERMISSION_CLASSES` is configured, so unlisted views are `AllowAny` |
| `IsAdminOrReadOnly` | `SAFE_METHODS` (`GET`/`HEAD`/`OPTIONS`) open to everyone; other methods need a staff member |
| `IsAuthenticated` | Any valid token |
| `IsAuthenticatedOrReadOnly` | `GET` open; other methods need a token |
| `IsRegisteredUser` | Staff pass unconditionally; everyone else needs `is_active` **and** `is_registered` |

"Staff member" is `apps.permissions.is_staff_member`: an authenticated, active user that is a
superuser, has `is_staff`, or carries `role in ('admin', 'moderator')`. Both classes route through
it, so an anonymous write is a clean 401 — it used to read `.role` off `AnonymousUser` and 500.

Staff are exempt from the `is_registered` check because they are provisioned by
[`seed_admin`](CONFIGURATION.md#bootstrap-admin-account) rather than by the OTP flow, and so never
have a `UserProfile`.

---

## Authentication

Sign-up is two calls: request a code, then confirm it. Confirming returns the JWT pair, so there is
no separate login step for a customer who has just signed up.

```
send-code ──► verify-code ──► (optional) register a profile
   │               │                        │
 caches the     creates the User        unlocks the
 pending        AND returns the        rental endpoints
 sign-up        JWT pair
```

Existing customers skip both and go straight to `/auth/login`.

#### Tunables

Every limit below is read from `env/.env`, so it can be retuned without a code change. Durations
are in seconds.

| Variable | Default | What it controls |
| --- | --- | --- |
| `OTP_CODE_TIMEOUT` | `360` | How long a sent code stays valid |
| `OTP_RESEND_TIMEOUT` | `120` | Wait before another code may be requested |
| `OTP_MAX_ATTEMPTS` | `3` | Wrong codes allowed before the address is locked out |
| `OTP_LOCKOUT_TIMEOUT` | `300` | How long that lockout lasts |
| `OTP_DEBUG_PRINT` | `DEBUG` | Print the code to the server console instead of emailing it |

### `POST /auth/send-code`

Generates a six-digit code and caches it in Redis together with the details needed to create the
account later. **Nothing is written to the database here** — an abandoned sign-up expires by itself
and leaves no half-made account. Public.

```json
{
  "username": "aziz",
  "email": "aziz@mail.com",
  "password": "KuchliParol2026"
}
```

`username` and `email` must both be free; the password is checked against
`AUTH_PASSWORD_VALIDATORS` now rather than at verify time, so a weak one is rejected before the
customer waits on a code.

**200 — code issued**

```json
{
  "message": "Verification code sent to aziz@mail.com",
  "attempts_left": 3,
  "expires_in": 360
}
```

**429 — too soon** (a previous code is still inside its resend window, or the address is locked out
after too many wrong codes)

```json
{ "message": "Please wait 254 seconds before requesting another code.", "retry_after": 254 }
```

**400** — the username or email is taken, or the password failed validation.

> **Delivery.** With `OTP_DEBUG_PRINT` on (the default under `DEBUG`) the code is **printed to the
> server console** as `[OTP] code sent to email … == Code: 123456` — no SMTP account needed to walk
> the flow. Turn it off in production and the code goes out over `EMAIL_HOST_*` instead.

### `POST /auth/verify-code`

Confirms the code, creates the `User`, clears every Redis key for the address and returns a JWT
pair — the customer is signed in and can be dropped straight on the main page. Public.

```json
{ "email": "aziz@mail.com", "code": 123456 }
```

**201** (**200** if the account already existed)

```json
{
  "message": "Account verified",
  "access": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9…",
  "refresh": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9…",
  "user": {
    "id": "a04ad434-285b-4ba3-b8ba-13011728d24e",
    "username": "aziz",
    "contact": "aziz@mail.com",
    "first_name": "",
    "last_name": "",
    "role": "user",
    "is_staff": false,
    "is_registered": false
  }
}
```

**400 — wrong code.** Each one spends a chance out of `OTP_MAX_ATTEMPTS`:

```json
{ "message": "Invalid code. 2 attempt(s) left.", "attempts_left": 2 }
```

Spending the last one locks the address for `OTP_LOCKOUT_TIMEOUT` and drops the pending sign-up, so
the flow has to restart at `/auth/send-code`:

```json
{ "message": "Too many wrong codes. Try again in 300 seconds.", "retry_after": 300, "attempts_left": 0 }
```

**400 — expired.** `{"message": "Code has expired. Please request a new one.", "expired": true}`

The counter lives in its own Redis key, outliving the code itself — asking for a fresh code does not
wipe a lockout, though a successful send does reset the count.

### `POST /auth/login`

Public. One endpoint for every account — an OTP-verified customer and the bootstrap admin both
log in here.

```json
{ "contact": "aziz", "password": "KuchliParol2026" }
```

Despite the field name, `contact` accepts any identifier the account is reachable by, in any
formatting. It is canonicalised, then matched against `User.contact` first and `User.username`
second (`CustomUserManager.get_by_natural_key`):

| Written as | Resolves to |
|---|---|
| `aziz` | `User.username` — the handle chosen at sign-up |
| `Aziz@Example.COM` | `User.contact` = `aziz@example.com` — lower-cased |
| `+998 90 100 10 10`, `901001010` | `User.contact` = `901001010` — punctuation stripped, `998` prefix dropped |
| `admin` | `User.contact` = `admin` — passed through, which is how the seeded admin signs in |

**200**

```json
{
  "access": "eyJhbGciOiJIUzI1NiIs…",
  "refresh": "eyJhbGciOiJIUzI1NiIs…",
  "user": {
    "id": "a04ad434-285b-4ba3-b8ba-13011728d24e",
    "username": "aziz",
    "contact": "aziz@mail.com",
    "first_name": "",
    "last_name": "",
    "role": "user",
    "is_staff": false,
    "is_registered": false
  }
}
```

The access token additionally carries `role`, `is_staff` and `is_superuser` claims, so a client can
decide whether to offer the admin area without a second request. They are a **display hint only** —
server-side authorisation always re-reads the database.

**401** — `{"detail": "No active account found with the given credentials"}` for a wrong password, an
unknown contact, or an inactive account alike. Login runs through Django's `authenticate()`, which
hashes a dummy password when no user matches, so the three cases are indistinguishable by timing.

### `POST /auth/token/refresh`

Standard simplejwt view. Public.

```json
{ "refresh": "eyJhbGciOiJIUzI1NiIs…" }
```

**200** → `{ "access": "eyJhbGciOiJIUzI1NiIs…" }`

There is no blacklist app installed, so a refresh token cannot be revoked before it expires.

### `GET /auth/user/status`

Public — answers for anonymous callers instead of rejecting them. Send the bearer token to get a
non-anonymous answer.

```json
{
  "is_authenticated": true,
  "user": { "id": "…", "contact": "admin", "first_name": "", "last_name": "",
            "role": "admin", "is_staff": true, "is_registered": true }
}
```

or, when anonymous:

```json
{ "is_authenticated": false, "user": null }
```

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

**403** if the caller is a customer with no profile:
`{"detail": "You need to register first to rent the car"}`

**400** if the caller passed `IsRegisteredUser` but still has no `UserProfile` — which is the case
for staff: `{"detail": "UserProfile is missing. Please complete profile first."}`. This previously
*returned* the exception rather than raising it, answering **201** without writing a row.

No validation is performed: drop-off may precede pick-up, dates may be in the past, the car may
already be booked for those dates, and no total price is computed. There is no `status` field.

### `GET /user/rentals`

`IsRegisteredUser`. Lists the caller's own bookings, scoped through `user__user=request.user`.

Previously filtered `user=self.request.user`, but `Rental.user` points at `UserProfile`, so Django
raised `ValueError: Must be a "UserProfile" instance` and the endpoint answered **500**.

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
| `POST` | `/auth/send-code` | — | Issues a 6-digit code, `OTP_CODE_TIMEOUT` TTL |
| `POST` | `/auth/verify-code` | — | Creates the user and returns the JWT pair |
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
