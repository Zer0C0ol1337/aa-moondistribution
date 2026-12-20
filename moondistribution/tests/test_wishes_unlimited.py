"""Moon wishes: with the limit set to 32767 a corp can tick any number of moons."""

from types import SimpleNamespace

from django.test import SimpleTestCase

from moondistribution.forms import parse_selection


class WishesUnlimitedTests(SimpleTestCase):
    def _moons(self, n):
        """Fake moons with ids 1..n."""
        return [SimpleNamespace(pk=i) for i in range(1, n + 1)]

    def test_no_limit_accepts_many_moons(self):
        """32767 = no limit: 60 ticked moons are accepted."""
        moons = self._moons(60)
        chosen, errors = parse_selection([m.pk for m in moons], moons, 32767)
        self.assertEqual(len(chosen), 60)
        self.assertEqual(errors, [])

    def test_limit_still_enforced_below_unlimited(self):
        """A real limit (10) still refuses 11 moons."""
        moons = self._moons(11)
        _, errors = parse_selection([m.pk for m in moons], moons, 10)
        self.assertEqual(len(errors), 1)
