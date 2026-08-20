"""Owner trust figures for the car-detail screen.

Every number here is read off data the app already holds. Nothing is stored and nothing is
estimated: where there is not enough history to answer honestly the answer is None, and the
client omits the line rather than printing a zero that reads like a bad score.

The design carries two distinct numbers that are easy to conflate — `response_time` is a
latency ("replies within an hour") and `response_rate` is a percentage. They are computed
separately here for that reason.
"""

from datetime import timedelta
from statistics import median

from django.db.models import Avg

from apps.models import Car, Rental, Thread

MIN_REPLIES_FOR_STATS = 3

WITHIN_AN_HOUR = 'within_an_hour'
WITHIN_A_DAY = 'within_a_day'
OVER_A_DAY = 'over_a_day'


def _first_reply_delays(user):
    """Seconds from the first message the owner received in a thread to their first answer.

    One delay per thread — the first reply is what "how fast does this host answer" is about.
    Returns the delays and the number of threads that ever asked anything, which is the
    denominator the response *rate* needs: a thread nobody ever wrote in is not an unanswered
    question.
    """
    delays = []
    asked = 0

    threads = Thread.objects.filter(car__author=user).prefetch_related('messages')
    for thread in threads:
        incoming_at = None
        for message in thread.messages.all():
            if message.sender_id != user.id:
                if incoming_at is None:
                    incoming_at = message.created_at
            elif incoming_at is not None:
                delays.append((message.created_at - incoming_at).total_seconds())
                break
        if incoming_at is not None:
            asked += 1

    return delays, asked


def _bucket(seconds):
    if seconds <= timedelta(hours=1).total_seconds():
        return WITHIN_AN_HOUR
    if seconds <= timedelta(days=1).total_seconds():
        return WITHIN_A_DAY
    return OVER_A_DAY


def owner_stats(user):
    """The `owner` block car detail carries. Never raises; unknown figures come back None."""
    trips_hosted = Rental.objects.filter(
        car__author=user, status=Rental.Status.COMPLETED,
    ).count()

    rating = Car.objects.filter(author=user).aggregate(v=Avg('reviews__stars'))['v']

    delays, asked = _first_reply_delays(user)
    if len(delays) < MIN_REPLIES_FOR_STATS:
        response_rate = None
        response_time = None
    else:
        response_rate = round(100 * len(delays) / asked) if asked else None
        response_time = _bucket(median(delays))

    return {
        'hosting_since': user.date_joined.year,
        'trips_hosted': trips_hosted,
        'rating': round(rating, 1) if rating is not None else None,
        'response_rate': response_rate,
        'response_time': response_time,
    }
