"""Moon name handling: which Corptools names count as moons, and roman vs arabic planet numbers."""

from django.test import SimpleTestCase

from moondistribution.providers import is_moon_name
from moondistribution.rarity import moon_key


class IsMoonNameTests(SimpleTestCase):
    def test_moon_names_are_accepted(self):
        self.assertTrue(is_moon_name("DIBH-Q VI - Moon 3"))
        self.assertTrue(is_moon_name("02V-BK 6 - Moon 15"))
        self.assertTrue(is_moon_name("K-9UG4 10 - Moon 2"))

    def test_stargates_planets_and_empty_names_are_rejected(self):
        self.assertFalse(is_moon_name("Stargate (O4T-Z5)"))
        self.assertFalse(is_moon_name("JO-32L VII"))
        self.assertFalse(is_moon_name("DIBH-Q VI"))
        self.assertFalse(is_moon_name(""))
        self.assertFalse(is_moon_name(None))


class MoonKeyTests(SimpleTestCase):
    def test_roman_and_arabic_planet_numbers_match(self):
        self.assertEqual(moon_key("02V-BK VI - Moon 15"), moon_key("02V-BK 6 - Moon 15"))
        self.assertEqual(moon_key("DIBH-Q VII - Moon 1"), moon_key("DIBH-Q 7 - Moon 1"))

    def test_case_and_spaces_are_ignored(self):
        self.assertEqual(moon_key("r-arkn 1 - moon 1"), moon_key("R-ARKN I - Moon 1"))
        self.assertEqual(moon_key("  R-ARKN I   - Moon 1 "), moon_key("R-ARKN I - Moon 1"))

    def test_different_moons_do_not_match(self):
        self.assertNotEqual(moon_key("02V-BK VI - Moon 15"), moon_key("02V-BK VI - Moon 16"))
        self.assertNotEqual(moon_key("02V-BK VI - Moon 15"), moon_key("02V-BK VII - Moon 15"))
