from typing import Any

from django.contrib.auth import authenticate
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.fields import CharField, EmailField, IntegerField
from rest_framework.serializers import Serializer
from rest_framework_simplejwt.serializers import PasswordField
from rest_framework_simplejwt.tokens import RefreshToken

from apps.models import User
from apps.serializers.user import UserModelSerializer
from apps.utils import check_contact, normalize_contact, normalize_phone


class SendCodeSerializer(Serializer):
    """Step 1 of sign-up: username, e-mail and password.

    Nothing is written to the database here — the three fields are parked in Redis alongside a
    one-time code, and `VerifyCodeSerializer` is what turns them into a `User`. That way an
    abandoned sign-up leaves no half-made account behind, and it expires by itself.
    """

    username = CharField(max_length=150, help_text='The handle this customer will sign in with')
    email = EmailField(help_text='Where the verification code is sent')
    password = PasswordField(max_length=128)

    def validate_username(self, username):
        username = username.strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError('That username is already taken.')
        return username

    def validate_email(self, email):
        email = email.strip().lower()
        if User.objects.filter(contact__iexact=email).exists():
            raise ValidationError('An account with that email already exists.')
        return email

    def validate_password(self, password):
        # Run Django's configured validators now rather than at verify time: a customer who
        # picks a weak password should hear about it before waiting on a code.
        try:
            validate_password(password)
        except DjangoValidationError as exc:
            raise ValidationError(list(exc.messages))
        return password

    def validate(self, attrs):
        # `find_contact_type`'s shape, built straight from the e-mail — sign-up no longer
        # accepts a bare phone number, so the type is never anything else.
        attrs['contact'] = {'type': 'email', 'value': attrs['email']}
        return attrs


class VerifyCodeSerializer(Serializer):
    """Step 2: the six digits from the e-mail.

    `check_contact` owns the attempt accounting — it spends one chance per wrong code, locks the
    contact out once `OTP_MAX_ATTEMPTS` is reached, and clears every Redis key for the contact
    the moment a code matches.
    """

    email = EmailField(help_text='The address the code was sent to')
    code = IntegerField()

    def validate_email(self, email):
        return email.strip().lower()

    def validate(self, attrs: dict[str, Any]) -> dict[Any, Any]:
        contact = {'type': 'email', 'value': attrs['email']}

        # Raises with the attempts left, or the seconds left on a lockout, when it does not.
        _, data = check_contact(contact, attrs['code'])

        user, created = User.objects.get_or_create(
            contact=contact['value'],
            defaults={
                'username': data.get('username'),
                'password': make_password(data['password']),
            },
        )

        attrs['user'] = user
        attrs['created'] = created
        return attrs


class LoginSerializer(Serializer):
    """Password login for any account — verified customers and the seeded admin alike.

    The identifier may be the username chosen at sign-up, the e-mail the code went to, a phone
    number or the admin's plain username: `normalize_contact` canonicalises it and
    `CustomUserManager.get_by_natural_key` tries `contact` before `username`.
    """

    contact = CharField(max_length=255, help_text='Username, e-mail or phone number')
    password = PasswordField(max_length=128)
    token_class = RefreshToken
    user = None

    default_error_messages = {
        "no_active_account": "No active account found with the given credentials"
    }

    def validate(self, attrs):
        # authenticate() runs the configured backends: it resolves the natural key, verifies the
        # hash and rejects inactive accounts. It also hashes a dummy password when no user matches,
        # so a wrong contact and a wrong password cost the same — no user enumeration by timing.
        self.user = authenticate(
            request=self.context.get('request'),
            contact=normalize_contact(attrs['contact']),
            password=attrs['password'],
        )

        if self.user is None:
            raise AuthenticationFailed(self.error_messages['no_active_account'], code='no_active_account')

        return attrs

    def get_data(self):
        return build_token_response(self.user)

    @classmethod
    def get_token(cls, user):
        return issue_token(user, cls.token_class)


def issue_token(user, token_class=RefreshToken):
    token = token_class.for_user(user)
    # Carried in the access token so a client can route to the admin area without an extra
    # round trip. Server-side authorisation still reads the database, never these claims.
    token['role'] = user.role
    token['is_staff'] = user.is_staff
    token['is_superuser'] = user.is_superuser
    return token


def build_token_response(user):
    """The `{access, refresh, user}` payload both login and verify-code answer with.

    Verify-code returns it too, so a customer who has just typed the right code is signed in
    and can be dropped on the main page without retyping the password.
    """
    refresh = issue_token(user)

    return {
        'access': str(refresh.access_token),
        'refresh': str(refresh),
        'user': UserModelSerializer(user).data,
    }
