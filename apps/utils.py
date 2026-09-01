import re
from random import randint

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError

# Every knob below comes from .env via settings, so the number of chances and the
# cool-off periods can be retuned without touching this module.


class OTPError(APIException):
    """A 400 that keeps `attempts_left` and `retry_after` as numbers.

    DRF's ValidationError runs every value through `_get_error_details`, which turns
    `{'attempts_left': 2}` into `{'attempts_left': ['2']}` — a string, inside a list. Assigning
    `detail` directly skips that, so the client can read the counter without unwrapping it.
    """

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, detail):
        self.detail = detail


def cache_ttl(key):
    """Seconds left on `key`, or 0 when it is gone or carries no expiry.

    Django's built-in RedisCache exposes no TTL call — that is a django-redis extra — so this
    reaches for the underlying client. `cache.make_key` is what applies KEY_PREFIX and the
    version, so the raw client is asked about exactly the key the cache API wrote.
    """
    client = cache._cache.get_client()
    ttl = client.ttl(cache.make_key(key))
    return ttl if ttl and ttl > 0 else 0


def get_login_data(value):
    """Redis key holding the pending sign-up (code + the account fields to create)."""
    return f"login:{value}"


def get_attempts_key(value):
    """Redis key counting wrong codes for one contact.

    Kept separate from the sign-up payload so the counter can outlive the code itself: that is
    what stops a customer from clearing a lockout simply by asking for a new code.
    """
    return f"login:attempts:{value}"


def get_lockout_key(value):
    """Redis key that exists only while a contact is locked out. Its TTL is the wait left."""
    return f"login:lockout:{value}"


def get_resend_key(value):
    """Redis key that exists only while the previous code is still inside its resend window."""
    return f"login:resend:{value}"


def get_lockout_ttl(value):
    """Seconds left on an active lockout, or 0 when the contact is free to try again."""
    return cache_ttl(get_lockout_key(value))


def get_resend_ttl(value):
    """Seconds left before a new code may be sent to this contact, or 0 when it may go now."""
    return cache_ttl(get_resend_key(value))


def send_code(data, expired_time=None):
    """Cache a fresh one-time code for `data['value']` and deliver it.

    Returns `(sent, ttl)`. `sent` False means the previous code is still within its resend
    window and `ttl` is the seconds left on it — the caller turns that into a message.

    A successful send resets the wrong-code counter: the customer is starting over with a code
    they have actually received, so the attempts they burned guessing the old one do not carry.
    """
    expired_time = settings.OTP_CODE_TIMEOUT if expired_time is None else expired_time
    contact = data['value']
    _contact = get_login_data(contact)

    # A lockout outranks everything: no new code while the customer is serving one out.
    locked_for = get_lockout_ttl(contact)
    if locked_for > 0:
        return False, locked_for

    resend_in = get_resend_ttl(contact)
    if resend_in > 0:
        return False, resend_in

    code = randint(100_000, 999_999)

    if settings.OTP_DEBUG_PRINT:
        # Dev delivery: the code goes to the server console. No SMTP account needed to walk
        # the sign-up flow end to end.
        print(f'[OTP] code sent to {data["type"]} {contact} == Code: {code}', flush=True)
    elif data['type'] == 'email':
        send_email(contact, code)
    else:
        print(f'[OTP] {data["type"]}: {contact} == Code: {code}', flush=True)

    cache.set(_contact, {
        'code': code,
        'type': data['type'],
        'username': data.get('username'),
        'password': data['password'],
        'account_type': data.get('account_type', 'client'),
    }, expired_time)

    cache.set(get_resend_key(contact), 1, settings.OTP_RESEND_TIMEOUT)
    cache.delete(get_attempts_key(contact))
    return True, 0


def check_contact(contact: str, code: int):
    """Match `code` against the cached sign-up, spending one attempt when it is wrong.

    Returns `(matched, payload)`. On the last wrong attempt the contact is locked out for
    `OTP_LOCKOUT_TIMEOUT` and the pending sign-up is dropped, so the flow restarts from
    /auth/send-code once the wait is over.
    """
    value = contact['value']

    locked_for = get_lockout_ttl(value)
    if locked_for > 0:
        raise OTPError({
            'message': f'Too many wrong codes. Try again in {locked_for} seconds.',
            'retry_after': locked_for,
            'attempts_left': 0,
        })

    data = cache.get(get_login_data(value))
    if data is None:
        raise OTPError({
            'message': 'Code has expired. Please request a new one.',
            'expired': True,
        })

    if data['code'] == code:
        clear_login_cache(value)
        return True, data

    # Wrong code. INCR is atomic, so two requests racing cannot both read the same count and
    # hand out one extra guess between them.
    attempts_key = get_attempts_key(value)
    cache.add(attempts_key, 0, settings.OTP_CODE_TIMEOUT + settings.OTP_LOCKOUT_TIMEOUT)
    used = cache.incr(attempts_key)
    attempts_left = max(settings.OTP_MAX_ATTEMPTS - used, 0)

    if attempts_left == 0:
        cache.set(get_lockout_key(value), 1, settings.OTP_LOCKOUT_TIMEOUT)
        cache.delete(get_login_data(value))
        cache.delete(get_resend_key(value))
        raise OTPError({
            'message': f'Too many wrong codes. Try again in {settings.OTP_LOCKOUT_TIMEOUT} seconds.',
            'retry_after': settings.OTP_LOCKOUT_TIMEOUT,
            'attempts_left': 0,
        })

    raise OTPError({
        'message': f'Invalid code. {attempts_left} attempt(s) left.',
        'attempts_left': attempts_left,
    })


def clear_login_cache(value):
    """Drop every Redis key this contact accumulated during sign-up.

    Called once the code matches: the pending payload, the wrong-code counter and the resend
    throttle have all served their purpose, and leaving the counter behind would carry stale
    attempts into the customer's next verification.
    """
    cache.delete_many([
        get_login_data(value),
        get_attempts_key(value),
        get_lockout_key(value),
        get_resend_key(value),
    ])


def normalize_phone(value):
    digits = re.findall(r'\d', value)
    if len(digits) < 9:
        raise ValidationError('Phone number must be at least 9 digits')
    phone = ''.join(digits)
    if len(phone) > 9 and phone.startswith('998'):
        phone = phone.removeprefix('998')
    return phone


# The letters Uzbekistan plates are actually printed with — I, O, Q, U, W and Y are skipped
# because they read as digits or don't appear on real plates, the same restriction the front
# end's cosmetic plate generator already applies (see RentCar_UI's lib/fleet.js).
PLATE_LETTERS = 'ABCDEFGHKLMNPRSTVXZ'
PLATE_PATTERN = re.compile(
    rf'^(\d{{2}})\s*([{PLATE_LETTERS}])\s*(\d{{3}})\s*([{PLATE_LETTERS}]{{2}})$'
)


def normalize_plate(value):
    """Canonicalise a plate to Uzbekistan's post-2009 standard: region, letter, serial, suffix.

    Accepts whatever spacing a host types in ("01A123BC", "01 A 123 BC") and always stores the
    same "01 A 123 BC" shape, so two owners can't register visually-identical plates that only
    differ in whitespace.
    """
    candidate = (value or '').strip().upper()
    match = PLATE_PATTERN.match(candidate)
    if not match:
        raise ValidationError(
            'Plate must match the Uzbekistan format: 2-digit region, letter, 3-digit serial, '
            '2-letter suffix (e.g. "01 A 123 BC").'
        )
    region, letter, serial, suffix = match.groups()
    return f'{region} {letter} {serial} {suffix}'


def find_contact_type(contact):
    """Classify a *sign-up* contact. Registration accepts an e-mail or a phone number only.

    The returned `value` is the canonical form that gets stored on `User.contact` and used as
    the Redis key, so send-code and verify-code always agree on the same string.
    """
    contact = (contact or '').strip()

    try:
        validate_email(contact)
        return {'type': 'email', 'value': contact.lower()}
    except DjangoValidationError:
        pass

    try:
        return {'type': 'phone', 'value': normalize_phone(contact)}
    except ValidationError:
        pass

    raise ValidationError({'message': 'contact must be phone number or email'})


def normalize_contact(value):
    """Canonicalise a *login* identifier the same way `find_contact_type` canonicalises a sign-up.

    Login is deliberately more permissive than registration: anything that is not an e-mail or a
    phone number is passed through unchanged, which is what lets a customer sign in with the
    username they chose and the seeded admin with a plain `admin`. Lookup goes through
    `CustomUserManager.get_by_natural_key`, which tries `contact` then `username`, so an
    unknown identifier simply fails authentication.
    """
    value = (value or '').strip()

    try:
        validate_email(value)
        return value.lower()
    except DjangoValidationError:
        pass

    try:
        return normalize_phone(value)
    except ValidationError:
        return value


def send_email(email: str, code: int):
    subject = 'Your RentCar verification code'
    message = f'please confirm the code {code}'
    send_mail(subject, message, settings.EMAIL_HOST_USER, [email])
