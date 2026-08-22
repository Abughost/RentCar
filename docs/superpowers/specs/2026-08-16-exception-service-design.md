# ExceptionService — one error envelope, one place to show it

**Date:** 2026-08-16
**Repos:** `RentCar` (backend, Django/DRF) · `RentCar_UI` (frontend, React/Vite)
**Status:** approved design, not yet implemented

## Problem

The API has no error contract. DRF is left at its defaults, so a failure comes back in
whichever shape the exception happened to take:

| Source | Shape |
|---|---|
| `NotAuthenticated`, `Conflict` (`apps/views.py:38`) | `{"detail": "..."}` |
| Serializer `ValidationError` | `{"field": ["message"]}` |
| `OTPError` (`apps/utils.py:16`) | `{"message": "...", "attempts_left": 2}` |

`RentCar_UI/src/api/client.js:68` compensates with `readError()` — twenty lines that guess
which of those three shapes arrived and flatten it into a sentence. The standard is therefore
built on the client, by inference, and only ever produces a string: there is no machine-readable
code telling the caller *what* went wrong, only text telling a human.

Downstream, each page catches its own error and renders it inline. A failure in a call nobody
wrote a `catch` for is silent.

## Goals

1. Every error the API returns carries the same envelope, built on the server.
2. The envelope names the error (`code`, `status`) as well as describing it (`message`).
3. The UI surfaces errors nobody explicitly handled, as a small transient toast in the
   top-right corner.
4. Errors that belong to a form field keep showing inline, next to the field.

## Non-goals

- Translating error messages. `LANGUAGE_CODE` is `en`, `LOCALE_PATHS` points at a directory
  that does not exist, and no `gettext` call exists in `apps/`. The `code` field is what makes
  translation possible later; adding it now would be scope without a consumer.
- Retry, offline queueing, or error reporting to a third-party service.
- Reworking the pages' existing inline error UI beyond opting them out of the toast.

## Part 1 — Backend: the envelope

### Shape

```json
{
  "error": {
    "code": "conflict",
    "status": 409,
    "message": "This car was just booked for those dates. Please pick another slot.",
    "details": {}
  }
}
```

| Field | Type | Meaning |
|---|---|---|
| `code` | string | Stable machine-readable identifier. Never localised, never reworded. |
| `status` | int | HTTP status, mirrored into the body so a client that has only the parsed payload still knows it. |
| `message` | string | One human-readable sentence. This is the string the UI shows. |
| `details` | object | Empty unless the error has structured extras. Field errors and OTP counters live here. |

`details` is always an object, never a list or null, so callers can index it without a guard.

### Where `code` comes from

DRF already carries a code on every exception — `APIException.default_code`, reachable via
`exc.get_codes()`. The handler reads it rather than inventing a parallel taxonomy:

| Exception | `code` | `status` |
|---|---|---|
| serializer `ValidationError` | `validation_error` | 400 |
| `OTPError` (`apps/utils.py:16`) | `otp_error` | 400 |
| `ResendTooSoon` (new, see below) | `resend_too_soon` | 429 |
| `NotAuthenticated` | `not_authenticated` | 401 |
| `AuthenticationFailed` | `authentication_failed` | 401 |
| `PermissionDenied` | `permission_denied` | 403 |
| `Http404` / `NotFound` | `not_found` | 404 |
| `MethodNotAllowed` | `method_not_allowed` | 405 |
| `Conflict` (`apps/views.py:38`) | `conflict` | 409 |
| `Throttled` | `throttled` | 429 |

`exc.get_codes()` on a serializer `ValidationError` returns a *dict* (`{"phone": ["min_length"]}`),
not a string. In that case the handler uses the flat `validation_error` and puts the per-field
codes nowhere — the field messages in `details` are what the UI needs, and a second parallel
tree of per-field codes has no consumer.

### Where `message` comes from

The flattening logic currently in `client.js`'s `readError()` moves here, as
`_first_message(detail)`:

- string → itself
- list → first element, recursively
- dict with a `message` key → that value, recursively (this is `OTPError`'s shape)
- dict otherwise → first value, recursively (serializer errors; `non_field_errors` and `detail`
  are not prefixed with the field name)
- nothing usable → the exception's `default_detail`

### Where `details` comes from

- Serializer `ValidationError`: the full `{field: [messages]}` dict, normalised so every value
  is a list of strings.
- `OTPError`: every key except `message`, values untouched. `OTPError` exists precisely to keep
  `attempts_left` an int rather than `["2"]` (see its docstring), and the handler must not undo
  that — `RentCar_UI/src/pages/Register.jsx:119` reads the number.
- Everything else: `{}`.

### The 500 boundary — deliberate

Unhandled exceptions (a `ZeroDivisionError` in a view) never reach a DRF exception handler;
Django's own handler produces an HTML response. This design does **not** try to intercept them.

Wrapping them would mean losing Django's debug page under `DEBUG=True`, which is the most useful
diagnostic the project has. Instead the frontend maps any response it cannot parse as an
envelope to `code: "server_error"`. That fallback is required regardless — for a Vite proxy 502,
an nginx error page, or a dropped connection — so no second mechanism is being built to cover
the 500 case.

### Hand-built error responses bypass the handler

An exception handler only sees exceptions. Two places build an error response by hand and
return it, so they would keep their old shape while everything around them changed:

**`apps/views.py:287` — the 429 resend throttle.** Must move to an exception, or it silently
regresses. `SendCodeAPIView` returns `{"message": "Please wait 45 seconds…", "retry_after": 45}`
without raising, so `parseError` would find no envelope, fall back to `server_error`, and
`Register.jsx`'s resend button would lose the one thing the customer needs — how long to wait.
A `ResendTooSoon(APIException)` alongside `Conflict` in `views.py` fixes it and carries
`retry_after` in `details`.

**`apps/views.py:379` — the health probe's 503.** Deliberately left alone. `{"status":
"degraded", "database": "ok", "cache": "error"}` is a diagnostic document read by a load
balancer, not a sentence for a person, and `apps/tests/test_health.py` asserts that shape.
"Every error uses the envelope" means every error a *client* has to display; the probe is not
one.

### Files

| File | Change |
|---|---|
| `apps/exceptions.py` | **new** — `exception_handler(exc, context)` plus the `_code_for` / `_first_message` / `_details` helpers. |
| `apps/utils.py:16` | `OTPError` gains `default_code = 'otp_error'` — it inherits `APIException`'s generic `'error'` today. |
| `apps/views.py` | **new** `ResendTooSoon(APIException)` next to `Conflict`; `SendCodeAPIView.post` raises it instead of returning a 429 by hand. |
| `../../../root/settings/local.py` | add `'EXCEPTION_HANDLER': 'apps.exceptions.exception_handler'` to `REST_FRAMEWORK` (line 166). |
| `root/settings/prod.py` | none — line 92 already spreads `**REST_FRAMEWORK`. |

`Conflict` and `OTPError` stay where they are. The codebase defines exceptions at their use
site, and consolidating all three into `apps/exceptions.py` is churn this change does not need.

### `exc.get_codes()` is unsafe here

The obvious way to read a code is DRF's own `exc.get_codes()`. It cannot be used: it walks the
detail and reads `.code` off each leaf, an attribute only `ErrorDetail` has. `OTPError` assigns
a plain dict holding real ints (that is the entire point of the class), so `get_codes()` raises
`AttributeError` on it. The handler reads the `default_code` class attribute instead, which is
always present.

### Tests

`apps/tests/test_exception_envelope.py` (new), following the existing `APITestCase` style and
reusing `apps/tests/factories.py`. Driven through real endpoints, not by calling the handler
directly, so the settings wiring is covered too:

1. Serializer validation error → `validation_error`, 400, `details` carries the field.
2. `OTPError` → `otp_error`, `details.attempts_left` is an **int**, not a string or list.
3. Unauthenticated request to a protected endpoint → `not_authenticated`, 401.
4. `Conflict` from the double-booking path → `conflict`, 409.
5. Unknown car id → `not_found`, 404.
6. `ResendTooSoon` → `resend_too_soon`, 429, `details.retry_after` is an **int**.
7. Every one of the above has all four keys, and `details` is a dict.

TDD: these tests are written first and fail before `apps/exceptions.py` exists.

The OTP and resend tests touch Redis (`CACHES` points at a real server, and the suite already
depends on it — `test_health` asserts the cache probe returns `ok`). They clean up with
`clear_login_cache(email)` from `apps/utils.py`, never `cache.clear()`: the cache has no
`KEY_PREFIX` and points at db 0, so a flush would take the developer's own data with it.

**Regression check:** no existing test asserts on an error response *body* — every error
assertion in `apps/tests/` is on `status_code` alone, except
`test_rental_race.py:test_the_conflict_explains_itself`, which does a substring match on
`str(res.data)` and still passes because the message survives inside the envelope. The full
78-test suite is the gate.

## Part 2 — Frontend: ExceptionService

### `src/api/client.js`

`ApiError` gains the envelope's fields:

```js
class ApiError extends Error {
  code      // 'conflict'   — what went wrong
  status    // 409
  message   // the sentence to show
  details   // { phone: [...] } | { attempts_left: 2 } | {}
  fieldError(field)   // unchanged signature, now reads from details
}
```

`readError()` is deleted. `parseError(data, status)` replaces it:

- envelope present (`data.error` with a `message`) → read it straight through
- anything else — HTML from Django, a proxy error page, a bare string → `code: 'server_error'`,
  `message` a generic sentence including the status
- `fetch` itself threw → `code: 'network_error'`, `status: 0`, keeping the existing
  "Is the backend running on port 8000?" text, which is genuinely useful in this project's
  dev setup

`fieldError(field)` keeps its signature and reads from `details`. No call site uses it today, but
it is the accessor the field-error migration below should adopt.

`err.data` stays available as the raw parsed body, for debugging. It is no longer the place to
read structured error data from — see the migration note below, which matters more than it looks.

**The emitter.** `client.js` is a plain module, not a React tree, so it cannot call `useToast()`.
It exports a subscription instead:

```js
export function subscribeErrors(fn)   // returns an unsubscribe function
```

`request()` publishes every `ApiError` to subscribers unless the call opted out. This keeps
`client.js` free of React imports and free of a circular dependency on the toast module.

**Opt-out.** `request(path, { silent: true })` suppresses publication. The error still throws;
only the toast is skipped. Not published, ever:

- `AbortError` — a cancelled request is not a failure
- calls made with `silent: true`
- the internal `auth/token/refresh` call, which is retry machinery, not a user action

### `src/state/ToastContext.jsx` (new)

Holds the toast queue. Exposes `useToast()` → `{ show, dismiss }` for code that wants to raise
one directly. Subscribes to `subscribeErrors` in a `useEffect` on mount.

- Auto-dismiss after 6s; the timer pauses while the pointer is over the toast.
- Deduplication: a toast whose `code` and `message` match one already on screen refreshes that
  toast's timer instead of stacking a second copy. Parallel failing requests produce one toast.
- Cap of 3 visible; the oldest is dropped when a fourth arrives.

Mounted in `src/main.jsx` inside `ThemeProvider` and outside `AuthProvider`, so `AuthContext`
can raise toasts too.

### `src/components/Toast.jsx` (new)

Presentation only — state lives in the context.

- `position: fixed; top: 80px; right: 16px; z-index: 60`. The nav is `position: relative`
  (`layout.css:10`) and roughly 68px tall, so 80px clears it; the exact offset gets verified in
  the browser.
- `max-width: 320px`, 13px body text — small, per the requirement.
- Header line: the message. Under it, dimmed and smaller: `409 · conflict`.
- A `×` dismiss button; the whole toast is not clickable, so text stays selectable.
- `role="alert"` and `aria-live="polite"`.
- Enter/exit transition suppressed under `prefers-reduced-motion: reduce`.
- Below 640px it spans the viewport (`left: 12px; right: 12px`) rather than crowding the corner.

Styles go in `src/styles/primitives.css` next to `.alert` (line 375) — the two are siblings, one
inline and one transient — using `--brick`, `--r-m` and the existing token set, so dark mode
works with no extra rules.

`src/pages/DesignSystem.jsx` gets a button that raises a sample toast, since that page is the
component catalogue.

### Call-site migration

These already render the error inline and pass `{ silent: true }`:

| File | Why |
|---|---|
| `pages/SignIn.jsx:35` | form submit, error under the form |
| `pages/Register.jsx` (4 sites: 96, 118, 145, 461) | form submit, field-level errors |
| `pages/Checkout.jsx:91` | form submit |
| `pages/Account.jsx:86` | form submit |
| `pages/owner/ListCar.jsx:68, 111` | form submit |
| `pages/Cars.jsx:136`, `News.jsx:22,91`, `CarDetail.jsx:93`, `TripLive.jsx:37`, `Checkout.jsx:52`, `Account.jsx:53` | page-level load failure — the page has no content to show, so a message that stays put is right; a toast that disappears is not |

Everything else keeps the automatic toast. That is the point of the default: the calls nobody
wrote a `catch` for stop failing silently.

**`err.data` → `err.details` — three sites that break quietly.** Three places read the raw
response body for structured data. Once the envelope lands, `err.data` is `{"error": {...}}` and
none of them error out — they just stop working:

| Site | Now | Becomes |
|---|---|---|
| `Register.jsx:119` | `err.data?.attempts_left` | `err.details?.attempts_left` |
| `Register.jsx:462` | `err.data && typeof err.data === 'object'` | `err.code === 'validation_error'` |
| `Register.jsx:463` | `setFieldErrors(err.data)` | `setFieldErrors(err.details)` |

Line 462 is the dangerous one: `err.data` remains a truthy object, so the guard still passes and
`setFieldErrors` is handed `{error: {...}}`. Every field lookup silently misses and the form
shows no field errors at all, with nothing in the console. These three edits are not optional
cleanup — they are part of making the envelope land correctly, and the browser check for the
sign-up flow exists to catch exactly this.

### Verification

`RentCar_UI` has no test runner and this change does not add a dependency to introduce one.
`parseError` is nonetheless pure, branchy logic — exactly the code that should not be verified
by clicking — so it is covered by `src/api/client.test.js` run through **`node --test`**, which
ships with Node and needs nothing installed. `package.json` gains `"test": "node --test"`.
`client.js` is already an ESM module and touches `localStorage` only inside function bodies, so
it imports cleanly under Node.

The rest — the toast, the theming, the opt-outs — is verified in the browser through the dev
server:

1. Stop the backend → a page load shows the `network_error` toast.
2. Submit the sign-in form with a wrong password → inline error, **no** toast.
3. Trigger a 404 (unknown car id) → toast reading the message plus `404 · not_found`.
4. Sign-up: submit the profile form with an invalid field → the field error appears under that
   field (covers the `Register.jsx:462` migration), and an out-of-range OTP code still shows the
   attempts counter (covers `Register.jsx:119`).
5. Toast renders correctly in light and dark theme, and at 375px width.

Screenshots accompany the result.

## Order of work

The backend contract lands first — the frontend has nothing to parse until it exists.

1. Backend: tests, then `apps/exceptions.py`, then settings wiring.
2. Frontend: `client.js` (`ApiError`, `parseError`, `subscribeErrors`).
3. Frontend: `ToastContext`, `Toast`, styles, `main.jsx` mount.
4. Frontend: `{ silent: true }` at the call sites listed above, plus the three
   `err.data` → `err.details` migrations in `Register.jsx`.
5. Browser verification.

Steps 1 and 2 are separate repos and separate commits.
