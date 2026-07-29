from typing import Any

from django.contrib.auth import authenticate
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.fields import CharField, IntegerField
from rest_framework.serializers import Serializer
from rest_framework_simplejwt.serializers import PasswordField
from rest_framework_simplejwt.tokens import RefreshToken

from apps.models import User
from apps.serializers.user import UserModelSerializer
from apps.utils import (check_contact, find_contact_type, normalize_contact,
                        normalize_phone)


class SendCodeSerializer(Serializer):
    contact = CharField(
        help_text="User email or phone number for verification",
        label="Email or Phone",
        default='901001010')

    first_name = CharField(max_length=255, default='Alijon')
    last_name = CharField(max_length=255, default='Valiyev')
    password = PasswordField(max_length=255)

    def validate_contact(self, contact):
        contact_data = find_contact_type(contact)
        user = User.objects.filter(contact=contact_data['value'])
        if user:
            raise ValidationError({'message': 'user already exist'})
        return contact_data


class VerifyCodeSerializer(Serializer):
    contact = CharField(help_text="User email or phone number for verification",
                        label="Email or Phone",
                        default='901001010')
    code = IntegerField()

    def validate_contact(self, contact):
        try:
            validate_email(contact)
            return {'type': 'email', 'value': contact}
        except DjangoValidationError:
            pass

        return {'type': 'phone', 'value': normalize_phone(contact)}

    def validate(self, attrs: dict[str, Any]) -> dict[Any, Any]:
        is_valid, data = check_contact(**attrs)
        if not is_valid:
            raise ValidationError({'message': 'invalid or expired code'})

        user, _ = User.objects.get_or_create(
            contact=attrs['contact']['value'],
            defaults={
                'first_name': data['first_name'],
                'last_name': data['last_name'],
                'password': make_password(data['password']),
            },
        )

        attrs['user'] = UserModelSerializer(user).data
        return attrs


class LoginSerializer(Serializer):
    """Password login for any account — OTP-verified customers and the seeded admin alike.

    Registration insists on a phone number or an e-mail, but login only needs to match a stored
    `User.contact`, so `normalize_contact` lets a plain admin username through unchanged.
    """

    contact = CharField(max_length=255, help_text='Phone number, e-mail or admin username')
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
        refresh = self.get_token(self.user)

        return {
            'access': str(refresh.access_token),
            'refresh': str(refresh),
            'user': UserModelSerializer(self.user).data,
        }

    @classmethod
    def get_token(cls, user):
        token = cls.token_class.for_user(user)
        # Carried in the access token so a client can route to the admin area without an extra
        # round trip. Server-side authorisation still reads the database, never these claims.
        token['role'] = user.role
        token['is_staff'] = user.is_staff
        token['is_superuser'] = user.is_superuser
        return token
