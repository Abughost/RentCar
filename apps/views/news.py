from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.viewsets import ModelViewSet

from apps.models import New
from apps.permissions import IsAdminOrReadOnly
from apps.serializers import NewsModelSerializer


@extend_schema_view(list=extend_schema(auth=[]),
                    retrieve=extend_schema(auth=[]))
@extend_schema(tags=['News'])
class NewsModelViewSet(ModelViewSet):
    queryset = New.objects.all()
    serializer_class = NewsModelSerializer
    permission_classes = [IsAdminOrReadOnly]
