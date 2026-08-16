from rest_framework.fields import CurrentUserDefault, HiddenField
from rest_framework.serializers import ModelSerializer

from apps.models.news import New


class NewsModelSerializer(ModelSerializer):
    # `author = CurrentUserDefault()` was not a field at all — CurrentUserDefault is a default
    # *value* class — so `author` was never written and the insert died on the non-null FK.
    # HiddenField keeps it out of the request body while still filling it from the caller.
    author = HiddenField(default=CurrentUserDefault())

    class Meta:
        model = New
        fields = 'id', 'title', 'description', 'image', 'author'
