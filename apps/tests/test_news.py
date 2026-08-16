"""Creating a news item.

`New.author` is a non-null FK that the request never carries — the serializer has to bind it
to the caller. It declared `author = CurrentUserDefault()`, which is a default *value* class
rather than a field, so nothing was ever written and the insert failed.
"""

import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.models import New
from apps.tests.factories import make_user

URL = '/en/api/v1/news'

# Smallest thing Pillow will accept as an image: a 1x1 transparent GIF.
ONE_PIXEL_GIF = (
    b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04'
    b'\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
)


class NewsCreateTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Every test here uploads a real file. Django rolls the database back after each
        # test but never touches the filesystem, so without an isolated MEDIA_ROOT this
        # writes a throwaway GIF straight into the real media/news/ directory — one per test
        # run, forever. The override is a class attribute (not settings.py) because nothing
        # outside this file should ever write here.
        cls._media_root = tempfile.mkdtemp(prefix='km0-test-media-')
        cls._media_override = override_settings(MEDIA_ROOT=cls._media_root)
        cls._media_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._media_override.disable()
        shutil.rmtree(cls._media_root, ignore_errors=True)
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        cls.staff = make_user('998900000009', role='admin', is_staff=True)

    def post_news(self, title='Fleet update'):
        return self.client.post(URL, {
            'title': title,
            'description': '<p>Available from Monday.</p>',
            'image': SimpleUploadedFile('cover.gif', ONE_PIXEL_GIF, content_type='image/gif'),
        }, format='multipart')

    def test_staff_can_create_a_news_item(self):
        self.client.force_authenticate(user=self.staff)

        res = self.post_news()

        self.assertEqual(res.status_code, 201, res.data)

    def test_the_created_item_is_attributed_to_the_caller(self):
        self.client.force_authenticate(user=self.staff)

        self.post_news()

        self.assertEqual(New.objects.get().author, self.staff)
