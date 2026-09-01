from rest_framework.fields import CurrentUserDefault, HiddenField, ImageField as DRFImageField
from rest_framework.serializers import ModelSerializer, Serializer
from rest_framework import serializers

from apps.models import User, UserProfile


class UserModelSerializer(ModelSerializer):
    photo = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ('id', 'username', 'contact', 'first_name', 'last_name',
                  'role', 'is_staff', 'is_registered', 'account_type', 'photo')
        read_only_fields = fields

    def get_photo(self, obj):
        if obj.photo:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.photo.url)
            return obj.photo.url
        return None


class UserUpdateSerializer(ModelSerializer):
    class Meta:
        model = User
        fields = ('username', 'first_name', 'last_name', 'account_type', 'photo')

    def validate_account_type(self, value):
        if value not in dict(User.AccountType.choices):
            raise serializers.ValidationError('Invalid account type.')
        return value


class VerifiedUserModelSerializer(ModelSerializer):
    user = HiddenField(default=CurrentUserDefault())

    class Meta:
        model = UserProfile
        exclude = ()
