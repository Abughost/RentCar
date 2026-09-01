from django.conf import settings
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import status
from rest_framework.fields import BooleanField, CharField
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.serializers import LoginSerializer, SendCodeSerializer, UserModelSerializer, VerifyCodeSerializer
from apps.serializers.auth import build_token_response
from apps.utils import send_code


@extend_schema(tags=['Auth'], auth=[])
class SendCodeAPIView(APIView):
    """Step 1 of sign-up. Parks username/e-mail/password in Redis behind a one-time code.

    In development the code is printed to the server console rather than e-mailed — see
    OTP_DEBUG_PRINT in settings.
    """

    serializer_class = SendCodeSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        payload = {
            **data['contact'],
            'username': data['username'],
            'password': data['password'],
            'account_type': data.get('account_type', 'client'),
        }

        sent, _ttl = send_code(payload)
        if sent:
            return Response({
                'message': f'Verification code sent to {data["email"]}',
                'attempts_left': settings.OTP_MAX_ATTEMPTS,
                'expires_in': settings.OTP_CODE_TIMEOUT,
            })

        # Either the previous code is still inside its resend window or the contact is locked
        # out after too many wrong guesses. Both come back as "wait this long".
        return Response(
            {'message': f'Please wait {_ttl} seconds before requesting another code.',
             'retry_after': _ttl},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
        )


@extend_schema(tags=['Auth'], auth=[], responses={200: inline_serializer(
    name='VerifyCodeResponse',
    fields={'access': CharField(), 'refresh': CharField(), 'user': UserModelSerializer()},
)})
class VerifyCodeAPIView(APIView):
    """Step 2. A matching code creates the account and signs the customer straight in.

    Tokens come back here so the front end can drop them on the main page without asking for
    the password a second time. A wrong code spends one of OTP_MAX_ATTEMPTS and answers 400
    with how many are left; the last one locks the contact out for OTP_LOCKOUT_TIMEOUT.
    """

    serializer_class = VerifyCodeSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        return Response(
            {'message': 'Account verified', **build_token_response(data['user'])},
            status=status.HTTP_201_CREATED if data['created'] else status.HTTP_200_OK,
        )


@extend_schema(tags=['Auth'], auth=[], responses={200: inline_serializer(
    name='LoginResponse',
    fields={'access': CharField(), 'refresh': CharField(), 'user': UserModelSerializer()},
)})
class LoginAPIView(APIView):
    """Exchange a contact + password for a JWT pair.

    One door for everybody: an OTP-verified customer and the seeded admin use the same endpoint.
    The admin never touches `/auth/send-code`, because `seed_admin` provisions the account
    already verified.
    """

    serializer_class = LoginSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.serializer_class(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        return Response(serializer.get_data(), status=status.HTTP_200_OK)


@extend_schema(tags=['Auth'], auth=[], responses={200: inline_serializer(
    name='AuthStatusResponse',
    fields={'is_authenticated': BooleanField(), 'user': UserModelSerializer(allow_null=True)},
)})
class CheckUserLogin(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        user = request.user
        if user.is_authenticated:
            return Response({'is_authenticated': True, 'user': UserModelSerializer(user, context={'request': request}).data})
        return Response({'is_authenticated': False, 'user': None})
