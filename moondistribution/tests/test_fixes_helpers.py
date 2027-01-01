"""Small helpers shared by the 0.2.6 regression tests."""

from datetime import date, timedelta

from django.utils import timezone

from moondistribution.models import Round


def round_for_test(name, status="draft"):
    """A round with the dates the model requires."""
    now = timezone.now()
    return Round.objects.create(
        name=name, application_start=now - timedelta(days=1), application_end=now + timedelta(days=6),
        evaluation_start=date.today() - timedelta(days=182), evaluation_end=date.today(), status=status,
    )
