"""Renter ↔ host conversations.

The access tests here are regression guards of the same class the 2026-08-16 audit closed on
rentals: a thread endpoint that trusts the URL and never asks whether the caller is in the
conversation.
"""

from django.db.utils import IntegrityError
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.models import Message, Thread
from apps.tests.factories import make_car, make_user


class ThreadModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000160')
        cls.renter = make_user('998900000161')
        cls.car = make_car(author=cls.owner, plate='12 B 640')

    def test_thread_pairs_a_car_with_a_renter(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)

        self.assertEqual(thread.car, self.car)
        self.assertEqual(thread.renter, self.renter)

    def test_host_is_read_through_the_car(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)

        self.assertEqual(thread.host, self.owner)

    def test_a_renter_has_only_one_thread_per_car(self):
        Thread.objects.create(car=self.car, renter=self.renter)

        with self.assertRaises(IntegrityError):
            Thread.objects.create(car=self.car, renter=self.renter)

    def test_messages_come_back_oldest_first(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        Message.objects.create(thread=thread, sender=self.renter, text='Is it free Friday?')
        Message.objects.create(thread=thread, sender=self.owner, text='It is.')

        self.assertEqual(
            list(thread.messages.values_list('text', flat=True)),
            ['Is it free Friday?', 'It is.'],
        )

    def test_a_message_starts_unread(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        message = Message.objects.create(thread=thread, sender=self.renter, text='Hello')

        self.assertIsNone(message.read_at)


class ThreadEndpointTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000170')
        cls.renter = make_user('998900000171')
        cls.stranger = make_user('998900000172')
        cls.car = make_car(author=cls.owner, plate='12 B 640')

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data

    def test_opening_a_thread_creates_it_once(self):
        self.client.force_authenticate(user=self.renter)

        first = self.client.post('/en/api/v1/threads', {'car': str(self.car.id)}, format='json')
        second = self.client.post('/en/api/v1/threads', {'car': str(self.car.id)}, format='json')

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data['id'], second.data['id'])
        self.assertEqual(Thread.objects.count(), 1)

    def test_a_renter_can_write_before_booking_anything(self):
        self.client.force_authenticate(user=self.renter)

        res = self.client.post('/en/api/v1/threads', {'car': str(self.car.id)}, format='json')

        self.assertEqual(res.status_code, 201)

    def test_a_host_cannot_message_their_own_car(self):
        self.client.force_authenticate(user=self.owner)

        res = self.client.post('/en/api/v1/threads', {'car': str(self.car.id)}, format='json')

        self.assertEqual(res.status_code, 400)

    def test_opening_a_thread_needs_a_car(self):
        self.client.force_authenticate(user=self.renter)

        res = self.client.post('/en/api/v1/threads', {}, format='json')

        self.assertEqual(res.status_code, 400)

    def test_both_sides_see_the_thread_in_their_list(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)

        for user in (self.renter, self.owner):
            self.client.force_authenticate(user=user)
            res = self.client.get('/en/api/v1/threads')
            ids = {row['id'] for row in self.rows(res)}
            self.assertIn(str(thread.id), ids, f'{user} could not see the thread')

    def test_a_stranger_sees_no_threads(self):
        Thread.objects.create(car=self.car, renter=self.renter)
        self.client.force_authenticate(user=self.stranger)

        res = self.client.get('/en/api/v1/threads')

        self.assertEqual(self.rows(res), [])

    def test_a_stranger_cannot_read_a_thread(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        self.client.force_authenticate(user=self.stranger)

        res = self.client.get(f'/en/api/v1/threads/{thread.id}/messages')

        self.assertEqual(res.status_code, 404)

    def test_a_stranger_cannot_post_to_a_thread(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        self.client.force_authenticate(user=self.stranger)

        res = self.client.post(
            f'/en/api/v1/threads/{thread.id}/messages', {'text': 'hello'}, format='json',
        )

        self.assertEqual(res.status_code, 404)
        self.assertEqual(Message.objects.count(), 0)

    def test_sender_cannot_be_spoofed(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        self.client.force_authenticate(user=self.renter)

        res = self.client.post(
            f'/en/api/v1/threads/{thread.id}/messages',
            {'text': 'hello', 'sender': str(self.owner.id)},
            format='json',
        )

        self.assertEqual(res.status_code, 201)
        self.assertEqual(Message.objects.get().sender, self.renter)

    def test_the_host_can_reply(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        self.client.force_authenticate(user=self.owner)

        res = self.client.post(
            f'/en/api/v1/threads/{thread.id}/messages', {'text': 'It is free.'}, format='json',
        )

        self.assertEqual(res.status_code, 201)
        self.assertEqual(Message.objects.get().sender, self.owner)

    def test_reading_a_thread_marks_incoming_messages_read(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        mine = Message.objects.create(thread=thread, sender=self.renter, text='out')
        theirs = Message.objects.create(thread=thread, sender=self.owner, text='in')
        self.client.force_authenticate(user=self.renter)

        self.client.get(f'/en/api/v1/threads/{thread.id}/messages')

        mine.refresh_from_db()
        theirs.refresh_from_db()
        self.assertIsNone(mine.read_at, 'own messages must not be marked read')
        self.assertIsNotNone(theirs.read_at)

    def test_thread_list_carries_the_unread_count(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        Message.objects.create(thread=thread, sender=self.owner, text='one')
        Message.objects.create(thread=thread, sender=self.owner, text='two')
        self.client.force_authenticate(user=self.renter)

        res = self.client.get('/en/api/v1/threads')

        self.assertEqual(self.rows(res)[0]['unread_count'], 2)

    def test_own_messages_never_count_as_unread(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        Message.objects.create(thread=thread, sender=self.renter, text='mine')
        self.client.force_authenticate(user=self.renter)

        res = self.client.get('/en/api/v1/threads')

        self.assertEqual(self.rows(res)[0]['unread_count'], 0)

    def test_thread_list_carries_the_last_message(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        Message.objects.create(thread=thread, sender=self.owner, text='one')
        Message.objects.create(thread=thread, sender=self.owner, text='two')
        self.client.force_authenticate(user=self.renter)

        res = self.client.get('/en/api/v1/threads')

        self.assertEqual(self.rows(res)[0]['last_message']['text'], 'two')

    def test_counterparty_is_whoever_the_reader_is_not(self):
        Thread.objects.create(car=self.car, renter=self.renter)

        self.client.force_authenticate(user=self.renter)
        as_renter = self.rows(self.client.get('/en/api/v1/threads'))[0]
        self.assertEqual(as_renter['counterparty']['id'], str(self.owner.id))

        self.client.force_authenticate(user=self.owner)
        as_owner = self.rows(self.client.get('/en/api/v1/threads'))[0]
        self.assertEqual(as_owner['counterparty']['id'], str(self.renter.id))

    def test_signing_in_is_required(self):
        res = self.client.get('/en/api/v1/threads')

        self.assertIn(res.status_code, (401, 403))
