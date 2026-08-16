"""The liveness/readiness probe the container healthcheck and load balancer call."""

from rest_framework.test import APITestCase

URL = '/en/api/v1/health'


class HealthEndpointTests(APITestCase):
    def test_is_reachable_without_authentication(self):
        res = self.client.get(URL)

        self.assertEqual(res.status_code, 200)

    def test_reports_the_database_and_cache_it_checked(self):
        res = self.client.get(URL)

        self.assertEqual(res.data['status'], 'ok')
        self.assertEqual(res.data['database'], 'ok')
        self.assertIn('cache', res.data)
