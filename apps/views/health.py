import logging

from django.core.cache import cache
from django.db import connection
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import status
from rest_framework.fields import CharField
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


@extend_schema(tags=['Ops'], auth=[], responses={200: inline_serializer(
    name='HealthResponse',
    fields={'status': CharField(), 'database': CharField(), 'cache': CharField()},
)})
class HealthAPIView(APIView):
    """Readiness probe for the container healthcheck and the load balancer.

    Answers 200 only when the request can actually reach Postgres and Redis — a process that
    is up but cannot serve a query should be taken out of rotation, not left receiving
    traffic. Degradation is reported per dependency so the cause is visible in the probe log.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        report = {'database': self._check(self._ping_database), 'cache': self._check(self._ping_cache)}
        healthy = all(value == 'ok' for value in report.values())

        if not healthy:
            logger.error('Health check failed: %s', report)

        return Response(
            {'status': 'ok' if healthy else 'degraded', **report},
            status=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    @staticmethod
    def _check(probe):
        try:
            probe()
        except Exception as exc:  # noqa: BLE001 — the probe must report, never raise
            return f'error: {exc.__class__.__name__}'
        return 'ok'

    @staticmethod
    def _ping_database():
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')

    @staticmethod
    def _ping_cache():
        cache.set('health:ping', 1, 5)
