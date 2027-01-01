"""process_rounds must not leave a round CLOSED when the Celery broker cannot queue the distribution."""

from datetime import date, timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from moondistribution import tasks
from moondistribution.models import Round


class ProcessRoundsBrokerTests(TestCase):
    def setUp(self):
        """One open round whose application week is over, so process_rounds picks it up."""
        self.round = Round.objects.create(
            name="Moon Distribution H1/2027", status=Round.Status.OPEN, distribution_approved=True,
            application_start=timezone.now() - timedelta(days=8),
            application_end=timezone.now() - timedelta(minutes=1),
            evaluation_start=date(2026, 6, 1), evaluation_end=date(2026, 11, 30),
        )

    def test_broker_down_reopens_the_round(self):
        """If queuing the distribution fails, the round is OPEN again, so the next run retries it."""
        with mock.patch.object(tasks.distribute_round, "delay", side_effect=ConnectionError("broker down")):
            tasks.process_rounds()
        self.round.refresh_from_db()
        self.assertEqual(self.round.status, Round.Status.OPEN)

    def test_queued_distribution_closes_the_round(self):
        """With a working broker the round is CLOSED and the distribution is queued once."""
        with mock.patch.object(tasks.distribute_round, "delay") as delay:
            tasks.process_rounds()
        self.round.refresh_from_db()
        self.assertEqual(self.round.status, Round.Status.CLOSED)
        delay.assert_called_once_with(self.round.pk)
