# ExceptionService Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the API one error envelope built on the server, and give the UI one place that shows the errors no page explicitly handled.

**Architecture:** A DRF `EXCEPTION_HANDLER` rewrites every error body into `{"error": {code, status, message, details}}`. On the client, `ApiError` reads that envelope directly and publishes to a module-level subscriber list; a `ToastProvider` subscribes and renders a small transient toast in the top-right corner. Calls that already show the error inline opt out with `{ silent: true }`.

**Tech Stack:** Django 5.2 + DRF (backend, `manage.py test`) · React 18 + Vite 5 (frontend, `node --test` for pure logic, browser for the rest)

**Spec:** `docs/superpowers/specs/2026-08-16-exception-service-design.md` (in the `RentCar` repo)

## Global Constraints

- **Two repos, separate commits.** `RentCar` = `/home/abughost/PycharmProjects/RentCar` (backend). `RentCar_UI` = `/home/abughost/PycharmProjects/RentCar_UI` (frontend). Never `git add` across them.
- **Backend Python:** `/home/abughost/PycharmProjects/RentCar/.venv/bin/python`. There is no `env/bin/python` — `env/` holds dotenv files.
- **Backend tests:** `.venv/bin/python manage.py test apps.tests` from the `RentCar` root. Baseline before this work: **78 tests, OK**. Requires Postgres and Redis to be up; both already are, since the suite passes today.
- **Envelope shape, exactly:** `{"error": {"code": <str>, "status": <int>, "message": <str>, "details": <object>}}`. `details` is always an object — never `null`, never a list.
- **Never use `exc.get_codes()`.** It reads `.code` off each leaf of the detail, which only `ErrorDetail` has; `OTPError` carries plain ints and it raises `AttributeError`. Use the `default_code` class attribute.
- **Never call `cache.clear()` in a test.** `CACHES` has no `KEY_PREFIX` and points at Redis db 0, shared with the developer's own data. Clean up with `clear_login_cache(email)` from `apps/utils.py`.
- **No new npm dependency.** Frontend tests run on `node --test`, which ships with Node (v22.20.0 here). `client.js` imports cleanly under Node — verified — because it touches `localStorage` only inside function bodies.
- **Frontend line width / style:** no semicolons, single quotes, 2-space indent — match the surrounding files.
- **Do not touch `HealthAPIView`** (`apps/views.py:360-380`). Its 503 body is a diagnostic document for a load balancer, deliberately outside the envelope.

---

## Task 1: The error envelope

**Files:**
- Create: `apps/exceptions.py`
- Create: `apps/tests/test_exception_envelope.py`
- Modify: `apps/utils.py:16-27` (`OTPError` gains `default_code`)
- Modify: `root/settings/local.py:166-174` (`REST_FRAMEWORK`)

**Interfaces:**
- Consumes: nothing — this is the first task.
- Produces: every 4xx from the API answers `{"error": {"code": str, "status": int, "message": str, "details": dict}}`. Codes in play after this task: `validation_error`, `otp_error`, `not_authenticated`, `authentication_failed`, `permission_denied`, `not_found`, `method_not_allowed`, `conflict`, `throttled`. Task 2 adds `resend_too_soon`; Task 3 parses this shape.

- [ ] **Step 1: Write the failing test**

Create `apps/tests/test_exception_envelope.py`:

```python
"""Every API failure leaves in the same envelope.

Before this, the shape depended on which exception fired: `{"detail": ...}` from APIException,
`{"field": [...]}` from a serializer, `{"message": ..., "attempts_left": 2}` from OTPError. The
front end compensated by guessing which of the three had arrived.

Driven through real endpoints rather than by calling the handler directly, so the
EXCEPTION_HANDLER wiring in settings is covered too.
"""

from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.tests.factories import make_car, make_profile, make_user
from apps.utils import clear_login_cache


class EnvelopeAssertions(APITestCase):
    """Shared shape check. Subclassed, never run on its own data."""

    def assert_envelope(self, res, *, code, status_code):
        self.assertEqual(res.status_code, status_code, res.data)
        self.assertIn('error', res.data, res.data)

        error = res.data['error']
        self.assertEqual(sorted(error), ['code', 'details', 'message', 'status'])
        self.assertEqual(error['code'], code)
        self.assertEqual(error['status'], status_code)
        self.assertIsInstance(error['message'], str)
        self.assertTrue(error['message'], 'message must not be empty')
        self.assertIsInstance(error['details'], dict)
        return error


class ValidationEnvelopeTests(EnvelopeAssertions):
    URL = '/en/api/v1/auth/send-code'

    def test_a_serializer_error_is_enveloped(self):
        res = self.client.post(self.URL, {
            'username': 'newcomer',
            'email': 'not-an-email',
            'password': 'TestPass123!',
        }, format='json')

        self.assert_envelope(res, code='validation_error', status_code=400)

    def test_the_field_that_failed_is_named_in_details(self):
        res = self.client.post(self.URL, {
            'username': 'newcomer',
            'email': 'not-an-email',
            'password': 'TestPass123!',
        }, format='json')

        details = res.data['error']['details']
        self.assertIn('email', details)
        self.assertIsInstance(details['email'], list)
        self.assertIsInstance(details['email'][0], str)

    def test_the_message_is_the_sentence_not_the_structure(self):
        res = self.client.post(self.URL, {
            'username': 'newcomer',
            'email': 'not-an-email',
            'password': 'TestPass123!',
        }, format='json')

        message = res.data['error']['message']
        self.assertNotIn('{', message)
        self.assertNotIn('[', message)


class NotAuthenticatedEnvelopeTests(EnvelopeAssertions):
    def test_an_anonymous_request_to_a_protected_route_is_enveloped(self):
        res = self.client.get('/en/api/v1/user/rentals')

        self.assert_envelope(res, code='not_authenticated', status_code=401)


class NotFoundEnvelopeTests(EnvelopeAssertions):
    def test_an_unknown_id_is_enveloped(self):
        res = self.client.get('/en/api/v1/cars/2f1c8a4e-0000-4000-8000-000000000000')

        self.assert_envelope(res, code='not_found', status_code=404)


class ConflictEnvelopeTests(EnvelopeAssertions):
    """The lost-race path. Mirrors test_rental_race.py, which injects the IntegrityError."""

    @classmethod
    def setUpTestData(cls):
        cls.alice = make_user('998900000031')
        cls.profile = make_profile(cls.alice)
        cls.car = make_car(author=make_user('998900000032'))

    def setUp(self):
        self.client.force_authenticate(user=self.alice)

    def test_a_lost_race_is_enveloped(self):
        clash = IntegrityError('violates exclusion constraint "rental_no_overlapping_booking"')
        start = timezone.now() + timedelta(days=5)

        with patch('apps.views.RentModelSerializer.save', side_effect=clash):
            res = self.client.post('/en/api/v1/user/rentals', {
                'car': str(self.car.id),
                'pick_up_location': 'Northgate',
                'drop_of_location': 'Northgate',
                'pick_up_data_time': start.isoformat(),
                'drop_of_data_time': (start + timedelta(days=3)).isoformat(),
                'payment_method': 'card',
            }, format='json')

        error = self.assert_envelope(res, code='conflict', status_code=409)
        self.assertIn('another slot', error['message'])


@override_settings(OTP_DEBUG_PRINT=True)
class OTPEnvelopeTests(EnvelopeAssertions):
    """OTPError exists to keep `attempts_left` an int. The envelope must not undo that."""

    EMAIL = 'envelope-otp@example.com'

    def setUp(self):
        clear_login_cache(self.EMAIL)
        self.addCleanup(clear_login_cache, self.EMAIL)
        sent = self.client.post('/en/api/v1/auth/send-code', {
            'username': 'envelopeotp',
            'email': self.EMAIL,
            'password': 'TestPass123!',
        }, format='json')
        self.assertEqual(sent.status_code, 200, sent.data)

    def test_a_wrong_code_is_enveloped(self):
        res = self.client.post('/en/api/v1/auth/verify-code', {
            'email': self.EMAIL,
            'code': 111111,
        }, format='json')

        self.assert_envelope(res, code='otp_error', status_code=400)

    def test_attempts_left_stays_a_number(self):
        res = self.client.post('/en/api/v1/auth/verify-code', {
            'email': self.EMAIL,
            'code': 111111,
        }, format='json')

        attempts_left = res.data['error']['details']['attempts_left']
        self.assertIsInstance(attempts_left, int)
        self.assertNotIsInstance(attempts_left, bool)

    def test_the_counter_is_not_repeated_inside_the_message_key_of_details(self):
        res = self.client.post('/en/api/v1/auth/verify-code', {
            'email': self.EMAIL,
            'code': 111111,
        }, format='json')

        self.assertNotIn('message', res.data['error']['details'])
```

- [ ] **Step 2: Run the tests to verify they fail**

Run from the `RentCar` root:

```bash
.venv/bin/python manage.py test apps.tests.test_exception_envelope -v 2
```

Expected: FAIL. Every test reports `KeyError: 'error'` or `AssertionError: 'error' not found in {...}` — the responses are still in DRF's default shapes.

- [ ] **Step 3: Write the handler**

Create `apps/exceptions.py`:

```python
"""One error envelope for the whole API.

Before this, a failure came back in whichever shape the exception happened to take:
`{"detail": ...}` from APIException, `{"field": [...]}` from a serializer, and
`{"message": ..., "attempts_left": 2}` from OTPError. The front end compensated by guessing
which of the three had arrived — the standard lived on the client, by inference, and carried
no machine-readable name for the failure.

Everything DRF raises now leaves as:

    {"error": {"code": ..., "status": ..., "message": ..., "details": {...}}}
"""

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.views import exception_handler as drf_exception_handler


def exception_handler(exc, context):
    """DRF's handler, with the response body rewritten into the envelope.

    Returns None for anything DRF does not recognise, exactly as DRF does. An unhandled
    exception therefore stays on Django's own 500 path and the debug page survives under
    DEBUG — the most useful diagnostic this project has. The front end maps any response it
    cannot parse as an envelope to `server_error`, which it needs regardless for a proxy
    error page or a dropped connection.
    """
    # DRF converts these two itself, but too late for us to read `default_code` off the right
    # class. Doing it first costs nothing: handing an already-converted NotFound back to DRF's
    # handler is a no-op.
    if isinstance(exc, Http404):
        exc = NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        return None

    detail = getattr(exc, 'detail', None)
    response.data = {
        'error': {
            'code': _code_for(exc),
            'status': response.status_code,
            'message': _first_message(detail) or _fallback_message(exc, response),
            'details': _details(exc, detail),
        },
    }
    return response


def _code_for(exc):
    """The stable identifier for this failure.

    `exc.get_codes()` looks like the right accessor and is not: it walks the detail reading
    `.code` off each leaf, an attribute only ErrorDetail has. OTPError assigns a plain dict
    holding real ints — the entire point of that class — so get_codes() raises AttributeError
    on it. `default_code` is a class attribute and is always there.

    A serializer ValidationError's codes are per-field (`{"phone": ["min_length"]}`) rather
    than one name for the failure, so it is flattened to a single code. The per-field messages
    in `details` are what a caller acts on.
    """
    if isinstance(exc, ValidationError):
        return 'validation_error'
    return getattr(exc, 'default_code', 'error')


def _first_message(detail):
    """The first human-readable sentence inside `detail`, or None.

    Non-string leaves are skipped rather than stringified, so OTPError's `attempts_left` can
    never surface as the error text.
    """
    if isinstance(detail, str):
        # ErrorDetail subclasses str; str() gives the plain value back.
        return str(detail)
    if isinstance(detail, dict):
        # OTPError and ResendTooSoon name their sentence explicitly; prefer it over key order.
        ordered = [detail['message']] if 'message' in detail else []
        ordered += [value for key, value in detail.items() if key != 'message']
        return _first_of(ordered)
    if isinstance(detail, (list, tuple)):
        return _first_of(detail)
    return None


def _first_of(values):
    for value in values:
        message = _first_message(value)
        if message:
            return message
    return None


def _fallback_message(exc, response):
    """For the exception that carried no sentence at all — an empty detail, or a bare list."""
    default = getattr(exc, 'default_detail', None)
    return str(default) if default else f'Request failed ({response.status_code}).'


def _details(exc, detail):
    """Structured extras — field errors, or OTPError's counters. Always a dict.

    `message` is dropped: it has already become `error.message`, and leaving it here would
    invite a client to read the same string from two places and drift between them.
    """
    if not isinstance(detail, dict):
        return {}

    is_validation = isinstance(exc, ValidationError)
    out = {}
    for key, value in detail.items():
        if key == 'message':
            continue
        plain = _plain(value)
        # A field's errors are a list whether the serializer raised one message or several,
        # so the client never has to type-test before indexing.
        out[key] = [plain] if is_validation and isinstance(plain, str) else plain
    return out


def _plain(value):
    """Unwrap ErrorDetail (a str subclass) into plain JSON types, leaving numbers as numbers."""
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, str):
        return str(value)
    return value
```

- [ ] **Step 4: Give `OTPError` its code**

In `apps/utils.py`, `OTPError` currently sets only `status_code`, so it inherits
`APIException.default_code`, which is the generic `'error'`. Add the code between
`status_code` and `__init__`:

```python
class OTPError(APIException):
    """A 400 that keeps `attempts_left` and `retry_after` as numbers.

    DRF's ValidationError runs every value through `_get_error_details`, which turns
    `{'attempts_left': 2}` into `{'attempts_left': ['2']}` — a string, inside a list. Assigning
    `detail` directly skips that, so the client can read the counter without unwrapping it.
    """

    status_code = status.HTTP_400_BAD_REQUEST
    default_code = 'otp_error'

    def __init__(self, detail):
        self.detail = detail
```

- [ ] **Step 5: Wire the handler into settings**

In `../../../root/settings/local.py`, add one line to the `REST_FRAMEWORK` dict at line 166. `prod.py:92`
already spreads `**REST_FRAMEWORK`, so it inherits this with no change of its own:

```python
REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'EXCEPTION_HANDLER': 'apps.exceptions.exception_handler',
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_FILTER_BACKENDS': ['django_filters.rest_framework.DjangoFilterBackend'],
    'DEFAULT_FILE_STORAGE': "minio_storage.storage.MinioMediaStorage",
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.CursorPagination',
}
```

- [ ] **Step 6: Run the new tests to verify they pass**

```bash
.venv/bin/python manage.py test apps.tests.test_exception_envelope -v 2
```

Expected: PASS, 10 tests.

If `OTPEnvelopeTests` errors during `setUp` with a 429 rather than a 200, a previous run left
the resend key in Redis. That means `clear_login_cache` was not reached — check that
`self.addCleanup` is registered *before* the `send-code` call, not after.

- [ ] **Step 7: Run the full suite as a regression gate**

```bash
.venv/bin/python manage.py test apps.tests
```

Expected: **88 tests, OK** (78 baseline + 10 new). No existing test asserts on an error
response body, so none should need editing. The one that comes close,
`test_rental_race.py:test_the_conflict_explains_itself`, substring-matches `str(res.data)` and
still finds `booked` / `another slot` inside the envelope.

If anything else fails, do not edit the assertion to match the new shape without reading it
first — a genuine break is exactly what this gate is for.

- [ ] **Step 8: Commit**

```bash
git add apps/exceptions.py apps/tests/test_exception_envelope.py apps/utils.py root/settings/local.py
git commit -m "feat(api): return every error in one envelope

DRF's defaults answered with three different shapes depending on which
exception fired, and client.js compensated by guessing between them. The
standard now lives on the server: code, status, message and details, with
OTPError's integer counters preserved through it."
```

---

## Task 2: The 429 resend throttle becomes an exception

**Files:**
- Modify: `apps/views.py:38-44` (add `ResendTooSoon` next to `Conflict`), `apps/views.py:271-291` (`SendCodeAPIView.post`)
- Modify: `apps/tests/test_exception_envelope.py` (append one test class)

**Interfaces:**
- Consumes: the envelope and `assert_envelope` from Task 1.
- Produces: `POST /auth/send-code` inside the resend window answers `429` with `code: "resend_too_soon"` and `details.retry_after` as an **int**. Task 5 relies on this for `Register.jsx`'s resend button.

**Why this task exists:** an exception handler only sees exceptions. `SendCodeAPIView` *returns*
its 429 by hand, so it would keep the old shape while everything around it changed — and
`Register.jsx`'s `handleResend` would fall back to a generic `server_error` message, losing the
one fact the customer needs: how long to wait.

- [ ] **Step 1: Write the failing test**

Append to `apps/tests/test_exception_envelope.py`:

```python
@override_settings(OTP_DEBUG_PRINT=True)
class ResendThrottleEnvelopeTests(EnvelopeAssertions):
    """The 429 SendCodeAPIView used to build by hand, so it never reached the handler."""

    EMAIL = 'envelope-resend@example.com'

    def setUp(self):
        clear_login_cache(self.EMAIL)
        self.addCleanup(clear_login_cache, self.EMAIL)

    def send(self):
        return self.client.post('/en/api/v1/auth/send-code', {
            'username': 'enveloperesend',
            'email': self.EMAIL,
            'password': 'TestPass123!',
        }, format='json')

    def test_a_second_code_inside_the_window_is_enveloped(self):
        self.assertEqual(self.send().status_code, 200)

        res = self.send()

        self.assert_envelope(res, code='resend_too_soon', status_code=429)

    def test_retry_after_stays_a_number(self):
        self.send()

        res = self.send()

        retry_after = res.data['error']['details']['retry_after']
        self.assertIsInstance(retry_after, int)
        self.assertGreater(retry_after, 0)

    def test_the_message_says_how_long_to_wait(self):
        self.send()

        res = self.send()

        self.assertIn('wait', res.data['error']['message'].lower())
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
.venv/bin/python manage.py test apps.tests.test_exception_envelope.ResendThrottleEnvelopeTests -v 2
```

Expected: FAIL — the response body is still `{'message': ..., 'retry_after': ...}`, so
`assertIn('error', res.data)` fails and the `details` lookups raise `KeyError: 'error'`.

- [ ] **Step 3: Add the exception**

In `apps/views.py`, directly below the existing `Conflict` class (line 38-44):

```python
class ResendTooSoon(APIException):
    """429 — a code already went to this contact and its window has not closed.

    Raised rather than returned so it lands in the same envelope as everything else. The
    caller needs `retry_after` as a number to count down against, which is why the detail is
    assigned directly: DRF would otherwise render 45 as ['45'].
    """

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    default_detail = 'Please wait before requesting another code.'
    default_code = 'resend_too_soon'

    def __init__(self, retry_after):
        self.detail = {
            'message': f'Please wait {retry_after} seconds before requesting another code.',
            'retry_after': retry_after,
        }
```

- [ ] **Step 4: Raise it instead of returning a 429**

Replace the tail of `SendCodeAPIView.post` (`apps/views.py:277-291`). The `Response` import and
everything above `sent, _ttl = send_code(payload)` stay as they are:

```python
        sent, _ttl = send_code(payload)
        if not sent:
            # Either the previous code is still inside its resend window or the contact is
            # locked out after too many wrong guesses. Both come back as "wait this long".
            raise ResendTooSoon(_ttl)

        return Response({
            'message': f'Verification code sent to {data["email"]}',
            'attempts_left': settings.OTP_MAX_ATTEMPTS,
            'expires_in': settings.OTP_CODE_TIMEOUT,
        })
```

Note the inverted branch: raising means the success path no longer needs to be nested inside
`if sent:`.

- [ ] **Step 5: Run the tests to verify they pass**

```bash
.venv/bin/python manage.py test apps.tests.test_exception_envelope -v 2
```

Expected: PASS, 13 tests.

- [ ] **Step 6: Run the full suite**

```bash
.venv/bin/python manage.py test apps.tests
```

Expected: **91 tests, OK**.

- [ ] **Step 7: Commit**

```bash
git add apps/views.py apps/tests/test_exception_envelope.py
git commit -m "fix(auth): raise the resend throttle instead of returning it

An exception handler only sees exceptions. SendCodeAPIView built its 429
by hand, so it was the one error that would have skipped the envelope --
and the front end would have shown a generic failure instead of how many
seconds are left."
```

---

## Task 3: `ApiError` reads the envelope

**Files:** (repo: `RentCar_UI`)
- Modify: `src/api/client.js:46-87` (`ApiError`, `readError`), `src/api/client.js:121-197` (`raw`, `request`)
- Create: `src/api/client.test.js`
- Modify: `package.json` (add the `test` script)

**Interfaces:**
- Consumes: the envelope from Tasks 1-2.
- Produces:
  - `ApiError` instances carrying `code: string`, `status: number`, `message: string`, `details: object`, `data: any` (raw body).
  - `parseError(data, status) -> {code, status, message, details}` — exported for tests.
  - `subscribeErrors(fn) -> unsubscribe` — `fn` is called with the `ApiError` for every failed request that did not opt out. Task 4 subscribes to this.
  - `request(path, {silent: true})` suppresses publication without suppressing the throw.

- [ ] **Step 1: Write the failing test**

Create `src/api/client.test.js`:

```js
/**
 * `parseError` is the one piece of client.js that is pure, branchy and easy to get subtly
 * wrong, so it is tested rather than clicked. Run with `npm test` — node --test ships with
 * Node, so this costs no dependency.
 */

import assert from 'node:assert/strict'
import { test } from 'node:test'

import { parseError } from './client.js'

test('reads the envelope the API sends', () => {
  const result = parseError(
    { error: { code: 'conflict', status: 409, message: 'Already booked.', details: {} } },
    409,
  )

  assert.equal(result.code, 'conflict')
  assert.equal(result.status, 409)
  assert.equal(result.message, 'Already booked.')
  assert.deepEqual(result.details, {})
})

test('keeps field errors reachable through details', () => {
  const result = parseError(
    {
      error: {
        code: 'validation_error',
        status: 400,
        message: 'Enter a valid email address.',
        details: { email: ['Enter a valid email address.'] },
      },
    },
    400,
  )

  assert.deepEqual(result.details.email, ['Enter a valid email address.'])
})

test('keeps OTP counters as numbers', () => {
  const result = parseError(
    {
      error: {
        code: 'otp_error',
        status: 400,
        message: 'Invalid code. 2 attempt(s) left.',
        details: { attempts_left: 2 },
      },
    },
    400,
  )

  assert.equal(result.details.attempts_left, 2)
})

test('falls back to server_error for a body that is not an envelope', () => {
  // What Django's own 500 page, or an nginx error page, actually delivers.
  const result = parseError('<!doctype html><title>Server Error (500)</title>', 500)

  assert.equal(result.code, 'server_error')
  assert.equal(result.status, 500)
  assert.match(result.message, /500/)
  assert.deepEqual(result.details, {})
})

test('falls back when the body is JSON but carries no envelope', () => {
  const result = parseError({ detail: 'Not found.' }, 404)

  assert.equal(result.code, 'server_error')
  assert.equal(result.status, 404)
})

test('falls back when there is no body at all', () => {
  const result = parseError(null, 502)

  assert.equal(result.code, 'server_error')
  assert.match(result.message, /502/)
})

test('always returns a details object, never null', () => {
  const result = parseError({ error: { code: 'throttled', status: 429, message: 'Slow down.' } }, 429)

  assert.deepEqual(result.details, {})
})
```

- [ ] **Step 2: Add the test script and run it to verify it fails**

In `package.json`, add to `scripts`:

```json
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview",
    "test": "node --test 'src/**/*.test.js'"
  },
```

The glob is not decoration. `node --test src/` does **not** work — Node treats a bare directory
argument as a module to execute and dies with `MODULE_NOT_FOUND`. Bare `node --test` works but
walks `dist/` as well. The quoted glob is the form that does what it says. (Verified on the
Node in this environment, v22.20.0.)

Run:

```bash
npm test
```

Expected: FAIL with `SyntaxError: The requested module './client.js' does not provide an export named 'parseError'`.

- [ ] **Step 3: Replace `readError` with `parseError`**

In `src/api/client.js`, replace the whole `/* --- errors */` block (lines 46-87 — the `ApiError`
class and `readError`) with:

```js
/* ------------------------------------------------------------------ errors */

export class ApiError extends Error {
  constructor({ code, status, message, details }, data) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.details = details
    // The raw body, for debugging. Structured data belongs in `details` — reading it from
    // here is what broke silently when the envelope landed.
    this.data = data
  }

  /** The first message the API gave us for `field`, if any. */
  fieldError(field) {
    const v = this.details?.[field]
    if (!v) return null
    return Array.isArray(v) ? String(v[0]) : String(v)
  }
}

/**
 * Read the API's error envelope: {error: {code, status, message, details}}.
 *
 * Anything else — Django's HTML 500 page, an nginx error page, a bare string — becomes
 * `server_error`. That fallback is not a nicety: the envelope only covers what DRF raises,
 * so an unhandled 500 or a dead proxy arrives here shapeless by design.
 */
export function parseError(data, status) {
  const envelope = data && typeof data === 'object' ? data.error : null

  if (envelope && typeof envelope.message === 'string' && envelope.message) {
    return {
      code: envelope.code || 'error',
      status: envelope.status || status,
      message: envelope.message,
      details: envelope.details && typeof envelope.details === 'object' ? envelope.details : {},
    }
  }

  return {
    code: 'server_error',
    status,
    message: `Something went wrong (${status}).`,
    details: {},
  }
}
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
npm test
```

Expected: PASS, 7 tests.

- [ ] **Step 5: Add the error subscription**

Still in `src/api/client.js`, immediately after the `parseError` block:

```js
/* ------------------------------------------------------------- publication */

/**
 * client.js is a plain module, not a React tree, so it cannot reach for a hook. Subscribers
 * register here and ToastProvider is the only one today. Keeping the direction this way round
 * leaves client.js free of React and free of a circular import.
 */
const errorSubscribers = new Set()

export function subscribeErrors(fn) {
  errorSubscribers.add(fn)
  return () => errorSubscribers.delete(fn)
}

function publishError(err) {
  errorSubscribers.forEach((fn) => fn(err))
}
```

- [ ] **Step 6: Publish from `request`, honouring `silent`**

Replace the tail of `request()` in `src/api/client.js` — the block from `if (!res.ok) throw ...`
— and the network-failure `catch` above it. The rest of `request` is unchanged:

```js
  let res
  try {
    res = await raw(url, options)
  } catch (err) {
    if (err.name === 'AbortError') throw err
    throw fail(
      {
        code: 'network_error',
        status: 0,
        message: 'Cannot reach the server. Is the backend running on port 8000?',
        details: {},
      },
      null,
      options,
    )
  }
```

and, at the end of the function:

```js
  if (!res.ok) throw fail(parseError(data, res.status), data, options)
  return data
```

with this helper placed just above `request()`:

```js
/**
 * Build the ApiError and, unless the caller opted out, hand it to the subscribers.
 *
 * `silent` is for calls that render the failure themselves — a form submit showing the error
 * under its field, or a page-level load showing it in place of the content. Everything else
 * gets the toast, which is the point: a call nobody wrote a catch for stops failing quietly.
 *
 * The token refresh needs no exclusion here: it goes out through a bare fetch (see
 * refreshAccess), not through request(), so it has never been able to reach this. A retried
 * call that fails on its second attempt genuinely failed, and must publish.
 */
function fail(parsed, data, options) {
  const err = new ApiError(parsed, data)
  if (!options.silent) publishError(err)
  return err
}
```

- [ ] **Step 7: Confirm two invariants — a check, not an edit**

1. `raw()` (`src/api/client.js:121-133`) destructures the options it needs by name and spreads
   nothing into `fetch`, so `silent` cannot leak onto the wire. Read it and confirm.
2. `refreshAccess()` (`src/api/client.js:99`) calls bare `fetch`, not `request()`, so a failed
   token refresh cannot publish an error of its own. Read it and confirm.

If either turns out otherwise, stop and say so rather than working around it — both are load-
bearing for the opt-out design.

- [ ] **Step 8: Run the tests and the build**

```bash
npm test && npm run build
```

Expected: 7 tests PASS, and Vite builds without errors. The build is what catches a typo in the
parts `node --test` does not reach.

- [ ] **Step 9: Commit**

```bash
git add src/api/client.js src/api/client.test.js package.json
git commit -m "feat(api): read the server's error envelope

readError() guessed between three response shapes because the API had no
contract. It has one now, so ApiError carries code, status, message and
details straight through. Failures also publish to subscribers, which is
how the toast will hear about the calls nobody wrote a catch for."
```

---

## Task 4: The toast

**Files:** (repo: `RentCar_UI`)
- Create: `src/state/ToastContext.jsx`, `src/components/Toast.jsx`
- Modify: `src/styles/primitives.css` (append after the `.alert` rules at line 375-386)
- Modify: `src/main.jsx:17-29` (mount the provider)
- Modify: `src/pages/DesignSystem.jsx` (a button that raises one)

**Interfaces:**
- Consumes: `subscribeErrors(fn)` from Task 3; the `ApiError` fields `code`, `status`, `message`.
- Produces: `<ToastProvider>` and `useToast() -> { show, dismiss }`, where `show({ message, code, status })` returns the toast's id and `dismiss(id)` removes it.

- [ ] **Step 1: Write the context**

Create `src/state/ToastContext.jsx`:

```jsx
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { subscribeErrors } from '../api/client'
import ToastStack from '../components/Toast'

/**
 * The one place API failures surface when no page claimed them.
 *
 * Pages that render an error themselves pass `{ silent: true }` to the API call and never
 * reach here; see the note on `fail()` in api/client.js.
 */

const ToastContext = createContext(null)

const DISMISS_AFTER = 6000
const MAX_VISIBLE = 3

let nextId = 0

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])
  const timers = useRef(new Map())

  /**
   * The queue is mirrored in a ref because `show` has to know the new toast's id *now*, to
   * arm its timer. A `setToasts(current => …)` updater cannot tell it — React runs that later,
   * and twice over under StrictMode, so an id read out of it is either stale or undefined.
   */
  const queue = useRef([])

  const dismiss = useCallback((id) => {
    const timer = timers.current.get(id)
    if (timer) {
      clearTimeout(timer)
      timers.current.delete(id)
    }
    queue.current = queue.current.filter((toast) => toast.id !== id)
    setToasts(queue.current)
  }, [])

  const arm = useCallback(
    (id) => {
      const existing = timers.current.get(id)
      if (existing) clearTimeout(existing)
      timers.current.set(id, setTimeout(() => dismiss(id), DISMISS_AFTER))
    },
    [dismiss],
  )

  const pause = useCallback((id) => {
    const timer = timers.current.get(id)
    if (timer) {
      clearTimeout(timer)
      timers.current.delete(id)
    }
  }, [])

  const show = useCallback(
    ({ message, code, status }) => {
      // Three parallel calls failing the same way is one problem, not three toasts. A match
      // refreshes the existing toast's timer instead of stacking a copy.
      const twin = queue.current.find((toast) => toast.code === code && toast.message === message)
      if (twin) {
        arm(twin.id)
        return twin.id
      }

      const id = ++nextId
      queue.current = [...queue.current, { id, message, code, status }].slice(-MAX_VISIBLE)
      setToasts(queue.current)
      arm(id)
      return id
    },
    [arm],
  )

  useEffect(() => subscribeErrors((err) => {
    show({ message: err.message, code: err.code, status: err.status })
  }), [show])

  // Timers outlive a toast only if the provider unmounts mid-flight; clear them then.
  useEffect(() => {
    const pending = timers.current
    return () => pending.forEach(clearTimeout)
  }, [])

  const value = useMemo(() => ({ show, dismiss }), [show, dismiss])

  return (
    <ToastContext.Provider value={value}>
      {children}
      <ToastStack toasts={toasts} onDismiss={dismiss} onPause={pause} onResume={arm} />
    </ToastContext.Provider>
  )
}

export function useToast() {
  const value = useContext(ToastContext)
  if (!value) throw new Error('useToast must be used inside a ToastProvider')
  return value
}
```

- [ ] **Step 2: Write the component**

Create `src/components/Toast.jsx`:

```jsx
import { Icon } from './primitives'

/**
 * Presentation only — the queue lives in state/ToastContext.jsx.
 *
 * Sibling of <Alert>: same job, different lifetime. Alert stays put on the page that owns the
 * error; a toast is for the failure no page claimed, so it arrives in the corner and leaves
 * on its own.
 */
export default function ToastStack({ toasts, onDismiss, onPause, onResume }) {
  if (!toasts.length) return null

  return (
    <div className="toaster" aria-live="polite">
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className="toast"
          role="alert"
          onMouseEnter={() => onPause(toast.id)}
          onMouseLeave={() => onResume(toast.id)}
        >
          <Icon name="shield" size="sm" className="toast__icon" />
          <div className="toast__body">
            <p className="toast__message">{toast.message}</p>
            {/* The code is what a bug report needs; the message is what the customer needs. */}
            <p className="toast__meta">
              {toast.status} · {toast.code}
            </p>
          </div>
          <button
            type="button"
            className="toast__close"
            onClick={() => onDismiss(toast.id)}
            aria-label="Dismiss"
          >
            ×
          </button>
        </div>
      ))}
    </div>
  )
}
```

- [ ] **Step 3: Style it**

Append to `src/styles/primitives.css`, directly after the `.alert--onDark` rule at line 386 —
the two belong together:

```css
/* ---------- toast ---------- */
/* The transient sibling of .alert: for failures no page claimed. Fixed, so it survives a
   scroll; below the nav, which is position:relative and about 68px tall. */
.toaster {
  position: fixed;
  top: 80px;
  right: 16px;
  z-index: 60;
  display: flex;
  flex-direction: column;
  gap: 8px;
  pointer-events: none;
}
.toast {
  pointer-events: auto;
  width: 320px;
  max-width: calc(100vw - 32px);
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 11px 12px;
  border-radius: var(--r-m);
  background: var(--bone-050);
  border: 1px solid var(--bone-200);
  border-left: 3px solid var(--brick);
  box-shadow: 0 8px 24px rgba(10, 29, 24, 0.16);
  animation: km0-toast-in 0.18s ease-out;
}
.toast__icon { color: var(--brick); margin-top: 1px; flex: none; }
.toast__body { min-width: 0; flex: 1; }
.toast__message { font-size: 13px; line-height: 1.45; color: var(--ink); margin: 0; overflow-wrap: anywhere; }
.toast__meta { font-family: var(--mono); font-size: 10px; letter-spacing: 0.02em; color: var(--ink-45); margin: 3px 0 0; }
.toast__close {
  flex: none; background: 0; border: 0; padding: 0 2px; cursor: pointer;
  font-size: 17px; line-height: 1; color: var(--ink-45); font-family: inherit;
}
.toast__close:hover { color: var(--ink); }

@keyframes km0-toast-in {
  from { opacity: 0; transform: translateX(12px); }
  to { opacity: 1; transform: none; }
}

/* The corner is too tight to read in on a phone; take the width instead. */
@media (max-width: 640px) {
  .toaster { top: 12px; left: 12px; right: 12px; }
  .toast { width: auto; }
}

@media (prefers-reduced-motion: reduce) {
  .toast { animation: none; }
}
```

Dark mode needs no rules of its own: every colour above is a token, and `tokens.css` already
redefines `--bone-050`, `--bone-200`, `--ink`, `--ink-45` and `--brick` under the dark theme.

- [ ] **Step 4: Mount the provider**

In `src/main.jsx`, wrap `AuthProvider` so that context can raise toasts too:

```jsx
createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <BookingProvider>
              <App />
            </BookingProvider>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>
    </BrowserRouter>
  </StrictMode>,
)
```

with the import added alongside the other providers:

```jsx
import { ToastProvider } from './state/ToastContext'
```

- [ ] **Step 5: Add it to the component catalogue**

`src/pages/DesignSystem.jsx` is one `export default function DesignSystem()` returning a
`<div className="page">` full of demo blocks — there is no `Section` helper to reuse. Because
the demo needs a hook, it has to be its own component. Add it above `DesignSystem` (after the
`SECONDARY` array at line 32):

```jsx
/** A toast cannot be shown from markup — it needs the hook, so the demo is its own component. */
function ToastDemo() {
  const { show } = useToast()
  return (
    <Button
      variant="outline"
      onClick={() =>
        show({
          message: 'This car was just booked for those dates. Please pick another slot.',
          code: 'conflict',
          status: 409,
        })
      }
    >
      Raise a toast
    </Button>
  )
}
```

Add the import next to the existing ones at the top:

```jsx
import { useToast } from '../state/ToastContext'
```

`Button` is already imported at line 4. Then place `<ToastDemo />` inside the page body,
alongside the other component demos — read the surrounding blocks and match the heading markup
they use (the file leans on `className="eyebrow"` for labels).

- [ ] **Step 6: Verify it builds and renders**

```bash
npm run build
```

Expected: builds clean.

Then start the preview and check the toast appears, using the DesignSystem button at
`/design-system`. Confirm in this order:

1. The toast appears top-right, below the nav, and reads `409 · conflict` under the message.
2. It disappears on its own after ~6 seconds.
3. Hovering it stops the countdown; leaving restarts it.
4. Clicking `×` removes it immediately.
5. Pressing the button three times fast produces **one** toast, not three (the dedupe).
6. Toggle the theme — it is readable in both.
7. At 375px width it spans the screen rather than hugging the corner.

- [ ] **Step 7: Commit**

```bash
git add src/state/ToastContext.jsx src/components/Toast.jsx src/styles/primitives.css src/main.jsx src/pages/DesignSystem.jsx
git commit -m "feat(ui): show unclaimed API failures as a toast

Every page caught its own errors, so a call nobody wrote a catch for
failed in silence. ToastProvider subscribes to the client's error stream
and puts what arrives in the top-right corner, with the status and code
under the message for when it turns into a bug report."
```

---

## Task 5: Opt the inline handlers out

**Files:** (repo: `RentCar_UI`)
- Modify: `src/api/endpoints.js` (thread `options` through the calls that lack it)
- Modify: `src/state/AuthContext.jsx:53, 77, 110`
- Modify: `src/pages/Register.jsx`, `src/pages/Checkout.jsx`, `src/pages/Account.jsx`, `src/pages/Cars.jsx`, `src/pages/News.jsx`, `src/pages/CarDetail.jsx`, `src/pages/TripLive.jsx`, `src/pages/owner/ListCar.jsx`

**`SignIn.jsx` is not in that list on purpose.** It never touches the API — it calls `signIn()`
from `AuthContext`, which is where `authApi.login` actually lives (`AuthContext.jsx:77`). The
opt-out belongs there. Adding it to `SignIn.jsx` would do nothing.

**Interfaces:**
- Consumes: `{ silent: true }` from Task 3; `err.details` from Task 3.
- Produces: nothing new. This task makes the two error surfaces stop overlapping.

**Two separate jobs here — do not conflate them:**

1. **`{ silent: true }`** on calls that already render the error, so it does not appear twice.
2. **`err.data` → `err.details`** in `Register.jsx`. This is a correctness fix, not tidying:
   `err.data` is now `{error: {…}}`, which is still a truthy object, so the guard at line 462
   still passes and `setFieldErrors` is handed a shape where every field lookup misses. The
   form shows no field errors and logs nothing.

- [ ] **Step 1: Thread `options` through `endpoints.js`**

Several auth and rental helpers take no `options` argument, so there is no way to pass
`silent`. Give them one, matching the style the `cars` helpers already use:

```js
export const auth = {
  sendCode: ({ username, email, password }, options) =>
    api.post('auth/send-code', { username, email, password }, { ...options, auth: false }),

  verifyCode: ({ email, code }, options) =>
    api.post(
      'auth/verify-code',
      { email, code: Number(String(code).replace(/\D/g, '')) },
      { ...options, auth: false },
    ),

  login: ({ contact, password }, options) =>
    api.post('auth/login', { contact, password }, { ...options, auth: false }),

  status: (options) => api.get('auth/user/status', options),

  createProfile: (profile, options) => api.post('auth/register', profile, options),
}
```

and for rentals:

```js
  create: (booking, options) => api.post('user/rentals', booking, options),

  cancel: (id, options) => api.del(`user/rentals/${id}`, options),
```

Leave every doc comment in place — they describe the endpoints, not the signatures.

- [ ] **Step 2: Silence the session checks and the sign-in**

`src/state/AuthContext.jsx`, three call sites:

```js
// line 53 — the bootstrap session check
const data = await authApi.status({ silent: true })
```

```js
// line 77 — signIn(); SignIn.jsx renders the message under the form
const data = await authApi.login({ contact, password }, { silent: true })
```

```js
// line 110 — refreshUser(), after the licence step
const data = await authApi.status({ silent: true })
```

Lines 53 and 110 matter more than they look. Both sit in a `catch` that deliberately swallows
the failure — "a network blip should not sign anyone out" (`AuthContext.jsx:61`). Without the
opt-out, that deliberate silence would become a toast on **every page load** while the backend
is down, for a check the code has already decided to ignore.

- [ ] **Step 3: Silence the form submits**

Add `{ silent: true }` as the trailing argument. Each already renders the message through
`setError` / `<Alert>`, so a toast would say it twice:

| File | Line | Call |
|---|---|---|
| `src/pages/Register.jsx` | 87 | `authApi.sendCode(...)` in `handleSignUp` |
| `src/pages/Register.jsx` | 112 | `authApi.verifyCode(...)` in `handleVerify` |
| `src/pages/Register.jsx` | 138 | `authApi.sendCode(...)` in `handleResend` |
| `src/pages/Register.jsx` | 459 | `authApi.createProfile(form)` |
| `src/pages/Checkout.jsx` | 77 | `rentalsApi.create({...})` |
| `src/pages/Account.jsx` | 84 | `rentalsApi.cancel(id)` |
| `src/pages/owner/ListCar.jsx` | 62 | `carsApi.brands() / .categories() / .colors()` — all three |
| `src/pages/owner/ListCar.jsx` | 108 | `carsApi.create(form)` |

For example, `Register.jsx`'s `handleResend` at line 138:

```js
      const res = await authApi.sendCode({
        username: account.username.trim(),
        email: pendingEmail,
        password: account.password,
      }, { silent: true })
```

and `ListCar.jsx` line 62, where all three go through one `Promise.all`:

```js
    Promise.all([
      carsApi.brands({ silent: true }),
      carsApi.categories({ silent: true }),
      carsApi.colors({ silent: true }),
    ])
```

- [ ] **Step 4: Silence the page-level loads**

Same treatment for the GETs that drive a whole page. When one fails the page has no content to
show, so a message that stays in place is right and a toast that vanishes is not. Each already
passes an `AbortController` signal — add `silent` to that same object, do not introduce a
second one:

| File | Line | Call |
|---|---|---|
| `src/pages/Cars.jsx` | 128 | `carsApi.list(query, { signal: ac.signal })` |
| `src/pages/News.jsx` | 19 | `newsApi.list({ signal: ac.signal })` |
| `src/pages/News.jsx` | 88 | `newsApi.detail(id, { signal: ac.signal })` |
| `src/pages/CarDetail.jsx` | 85 | `carsApi.detail(id, { signal: ac.signal })` |
| `src/pages/TripLive.jsx` | 31 | `rentalsApi.detail(id, { signal: ac.signal })` |
| `src/pages/Checkout.jsx` | 45 | `carsApi.detail(carId, { signal: ac.signal })` |
| `src/pages/Account.jsx` | 37 | `rentalsApi.mine({ signal: ac.signal })` |

So, for `Cars.jsx` line 128:

```js
      carsApi
        .list(query, { signal: ac.signal, silent: true })
```

**Leave these alone — they are meant to toast.** `Home.jsx:31-33`, `useOwnerFleet.js:31-32`,
`Confirmed.jsx:44`, `TripLive.jsx:34` and `Account.jsx:46` all end in `.catch(() => null)` or
`.catch(() => [])`: they degrade quietly and show the customer nothing at all. A toast is the
only signal those failures have. The dedupe in `ToastContext` collapses the parallel ones —
`Home.jsx` firing three failed requests produces one toast, not three.

- [ ] **Step 5: Fix the three `err.data` reads in `Register.jsx`**

At line 119, in `handleVerify`:

```js
      const left = err instanceof ApiError ? err.details?.attempts_left : null
```

At lines 462-463, in the profile step:

```js
      if (err instanceof ApiError && err.code === 'validation_error') {
        setFieldErrors(err.details)
      }
```

Then confirm nothing else reads the raw body:

```bash
grep -rn "err\.data" src/
```

Expected: no output.

- [ ] **Step 6: Build and check the wiring**

```bash
npm test && npm run build
```

Expected: 7 tests PASS, build clean.

Then confirm nothing renders its error twice:

```bash
grep -rn "setError(err\.message)\|setRefError(err\.message)" src/
```

Every line that comes back belongs to a handler whose API call must carry `silent: true`. Walk
the list against Steps 3 and 4 and confirm each one is covered — that is the whole invariant of
this task, in one grep.

- [ ] **Step 7: Commit**

```bash
git add src/api/endpoints.js src/state/AuthContext.jsx src/pages
git commit -m "fix(ui): keep claimed errors out of the toast

Forms and page loads already render their own failure, so they opt out
with silent:true rather than saying it twice. Register.jsx also moves off
err.data: with the envelope in place that is {error:{...}}, which is
still truthy, so the field-error guard passed and every lookup missed."
```

---

## Task 6: End-to-end verification

**Files:** none, unless a check fails.

**Interfaces:**
- Consumes: everything from Tasks 1-5.
- Produces: evidence, and screenshots for the user.

Run the backend and the frontend together and confirm the whole path. Both servers must be up:
the backend on :8000, and the Vite dev server through the preview tooling (never a bare
`npm run dev` in a shell).

- [ ] **Step 1: Full backend suite, one more time**

```bash
.venv/bin/python manage.py test apps.tests
```

Expected: **91 tests, OK**.

- [ ] **Step 2: Confirm the envelope on the wire**

With the backend running:

```bash
curl -s -i http://localhost:8000/en/api/v1/user/rentals
```

Expected: `HTTP/1.1 401` and a body of exactly
`{"error":{"code":"not_authenticated","status":401,"message":"Authentication credentials were not provided.","details":{}}}`.

- [ ] **Step 3: The network-error toast**

Stop the backend, then load any page that fetches. Expected: one toast reading
"Cannot reach the server. Is the backend running on port 8000?" with `0 · network_error`
beneath it. Restart the backend afterwards.

- [ ] **Step 4: Inline, not toast**

Sign in with a wrong password. Expected: the message appears under the form **and no toast
appears**. This is the check that Task 5 Step 2 landed.

- [ ] **Step 5: Toast, not inline**

Navigate to a car id that does not exist. Expected: a toast reading the message with
`404 · not_found`.

- [ ] **Step 6: The sign-up regressions**

This is the check for Task 5 Step 4, and the reason those edits are not optional.

1. Start a sign-up with an email that already has an account. Expected: the field error appears
   **under the email field**, not only as a sentence at the top.
2. Start a fresh sign-up, then enter a wrong code. Expected: the attempts counter shows a
   number ("2 attempt(s) left"), not a blank.
3. Press "resend" immediately after a code was sent. Expected: the message names the seconds to
   wait — this is the Task 2 path.

- [ ] **Step 7: Theme and width**

Raise a toast from `/design-system`, then: toggle light/dark and confirm it stays readable in
both; resize to 375px and confirm it spans the screen instead of crowding the corner.

- [ ] **Step 8: Report**

Send the user screenshots of the toast in light and dark, and the `curl` output from Step 2.
State plainly what passed and what did not — if a check failed, say so with the output rather
than describing the feature as done.

---

## Notes for the executor

**The `err.data` trap.** If the sign-up form stops showing field errors, the cause is almost
certainly a missed `err.data` → `err.details` migration. It produces no console error, because
`{error: {...}}` is a perfectly good truthy object.

**If a backend test fails after Task 1** and the assertion is about an error body, read it
before editing. The baseline suite asserts on status codes only, so a body assertion failing
means something genuinely changed shape that was not meant to.

**Do not widen the envelope to cover 500s.** Returning `None` from the handler for unrecognised
exceptions is deliberate — it preserves Django's debug page — and `parseError`'s `server_error`
fallback is what covers the client side. This is written up in the spec under "The 500
boundary".
