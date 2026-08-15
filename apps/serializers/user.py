from rest_framework.fields import CurrentUserDefault, HiddenField
from rest_framework.serializers import ModelSerializer

from apps.models import User, UserProfile


class UserModelSerializer(ModelSerializer):
    class Meta:
        model = User
        # role/is_staff tell a client which landing page to open — the admin site or the
        # customer area. is_registered says whether the OTP flow still has to be walked.
        fields = ('id', 'username', 'contact', 'first_name', 'last_name',
                  'role', 'is_staff', 'is_registered')
        read_only_fields = fields


class VerifiedUserModelSerializer(ModelSerializer):
    user = HiddenField(default=CurrentUserDefault())

    class Meta:
        model = UserProfile
        exclude = ()
