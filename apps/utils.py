import re
from random import randint

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from redis import Redis
from rest_framework import status
from rest_framework.exceptions import ValidationError

from root.settings import EMAIL_HOST_USER


def get_login_data(value):
    return f"login:{value}"


def send_code(data, expired_time=360):
    redis = Redis.from_url(settings.CACHES['default']['LOCATION'])
    _contact = get_login_data(data['value'])
    _ttl = redis.ttl(f':1:{_contact}')
    code = randint(100_000, 999_999)

    if _ttl > 0:
        return False, _ttl

    print('send code start ')
    if data['type'] == 'email':
        print('email sending')
        send_email(data['value'], code)
    else:
        print(f'{data['type']}: {data['value']} == Code: {code}')

    _data = {
        'code': code,
        'type': data['type'],
        'first_name': data['first_name'],
        'last_name': data['last_name'],
        'password': data['password']
    }
    cache.set(_contact, _data, expired_time)
    return True, 0


def check_contact(contact: str, code: int):
    _contact = get_login_data(contact['value'])
    _data = cache.get(f"{_contact}")
    if _data is None:
        raise ValidationError('Invalid email or phone number', status.HTTP_404_NOT_FOUND)
    return _data['code'] == code , _data


def normalize_phone(value):
    digits = re.findall(r'\d', value)
    if len(digits) < 9:
        raise ValidationError('Phone number must be at least 9 digits')
    phone = ''.join(digits)
    if len(phone) > 9 and phone.startswith('998'):
        phone = phone.removeprefix('998')
    return phone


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

    raise ValidationError({'message' : 'contact must be phone number or email'})


def normalize_contact(value):
    """Canonicalise a *login* identifier the same way `find_contact_type` canonicalises a sign-up.

    Login is deliberately more permissive than registration: anything that is not an e-mail or a
    phone number is passed through unchanged, which is what lets the seeded admin sign in with a
    plain username such as `admin`. Lookup still goes through `User.contact`, so an unknown
    identifier simply fails authentication.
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
    subject = 'Hello world'
    message = f'please confirm the code {code}'
    send_mail(subject, message, EMAIL_HOST_USER, [email])
