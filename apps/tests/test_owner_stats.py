"""What a car's detail page says about the person behind it."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.models import Message, Rental, Thread
from apps.stats import MIN_REPLIES_FOR_STATS, owner_stats
from apps.tests.factories import make_car, make_profile, make_rental, make_user


class OwnerStatsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000180')
        cls.renter = make_user('998900000181')
        cls.profile = make_profile(cls.renter)
        cls.car = make_car(author=cls.owner, plate='12 B 640')

    def reply_after(self, thread, minutes):
        """A question, then an answer that reads as `minutes` later."""
        asked = Message.objects.create(thread=thread, sender=self.renter, text='?')
        Message.objects.create(thread=thread, sender=self.owner, text='!')
        # created_at is auto_now_add, so an assigned value is ignored; rewrite the row.
        Message.objects.filter(pk=asked.pk).update(
            created_at=timezone.now() - timedelta(minutes=minutes),
        )

    def threads_with_replies(self, count, prefix, minutes):
        for i in range(count):
            car = make_car(author=self.owner, plate=f'{prefix} {i:03d}')
            self.reply_after(Thread.objects.create(car=car, renter=self.renter), minutes)

    def test_hosting_since_is_the_year_they_joined(self):
        self.assertEqual(owner_stats(self.owner)['hosting_since'], self.owner.date_joined.year)

    def test_trips_hosted_counts_only_completed_rentals(self):
        make_rental(self.profile, self.car, days_from_now=1, status=Rental.Status.COMPLETED)
        make_rental(self.profile, self.car, days_from_now=40, status=Rental.Status.CANCELLED)

        self.assertEqual(owner_stats(self.owner)['trips_hosted'], 1)

    def test_rating_is_none_without_reviews(self):
        self.assertIsNone(owner_stats(self.owner)['rating'])

    def test_stats_are_null_before_three_replies(self):
        self.reply_after(Thread.objects.create(car=self.car, renter=self.renter), 10)

        stats = owner_stats(self.owner)
        self.assertIsNone(stats['response_rate'])
        self.assertIsNone(stats['response_time'])

    def test_response_time_buckets_a_fast_owner_within_an_hour(self):
        self.threads_with_replies(MIN_REPLIES_FOR_STATS, '99 X', minutes=10)

        self.assertEqual(owner_stats(self.owner)['response_time'], 'within_an_hour')

    def test_response_time_buckets_a_same_day_owner(self):
        self.threads_with_replies(MIN_REPLIES_FOR_STATS, '89 X', minutes=60 * 5)

        self.assertEqual(owner_stats(self.owner)['response_time'], 'within_a_day')

    def test_response_time_buckets_a_slow_owner(self):
        self.threads_with_replies(MIN_REPLIES_FOR_STATS, '88 X', minutes=60 * 30)

        self.assertEqual(owner_stats(self.owner)['response_time'], 'over_a_day')

    def test_response_rate_is_a_percentage_of_threads_replied_to(self):
        self.threads_with_replies(MIN_REPLIES_FOR_STATS, '77 X', minutes=10)

        silent_car = make_car(author=self.owner, plate='77 X 999')
        silent = Thread.objects.create(car=silent_car, renter=self.renter)
        Message.objects.create(thread=silent, sender=self.renter, text='anyone?')

        # Replied to 3 of the 4 threads that ever asked anything.
        self.assertEqual(owner_stats(self.owner)['response_rate'], 75)

    def test_a_thread_nobody_ever_wrote_in_does_not_count_against_the_rate(self):
        self.threads_with_replies(MIN_REPLIES_FOR_STATS, '66 X', minutes=10)
        empty_car = make_car(author=self.owner, plate='66 X 999')
        Thread.objects.create(car=empty_car, renter=self.renter)

        self.assertEqual(owner_stats(self.owner)['response_rate'], 100)


class CarDetailOwnerTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000190')
        cls.car = make_car(author=cls.owner, plate='12 B 640')

    def test_car_detail_carries_the_owner_block(self):
        res = self.client.get(f'/en/api/v1/cars/{self.car.id}')

        self.assertEqual(res.status_code, 200)
        owner = res.data['owner']
        self.assertEqual(owner['hosting_since'], self.owner.date_joined.year)
        self.assertEqual(owner['trips_hosted'], 0)
        self.assertIsNone(owner['response_rate'])
        self.assertIsNone(owner['response_time'])
