"""Deleting a moon from the moon list (officer only, POST only)."""

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.eveonline.models import EveCharacter

from moondistribution.models import Moon


class MoonDeleteTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("officer")
        char = EveCharacter.objects.create(
            character_id=9001, character_name="officer", corporation_id=2001,
            corporation_name="Officer Corp", corporation_ticker="OFC",
            alliance_id=1001, alliance_name="Test Alliance", alliance_ticker="TST",
        )
        CharacterOwnership.objects.create(user=user, character=char, owner_hash="hash9001")
        user.profile.main_character = char
        user.profile.save()
        user.user_permissions.add(
            Permission.objects.get(codename="mining_officer", content_type__app_label="moondistribution"),
        )
        self.officer = User.objects.get(pk=user.pk)
        self.moon = Moon.objects.create(name="02V-BK VI - Moon 15")
        self.url = reverse("moondistribution:moon_delete", args=[self.moon.pk])

    def test_post_deletes_the_moon(self):
        self.client.force_login(self.officer)
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse("moondistribution:moons"))
        self.assertFalse(Moon.objects.filter(pk=self.moon.pk).exists())

    def test_get_does_not_delete(self):
        self.client.force_login(self.officer)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Moon.objects.filter(pk=self.moon.pk).exists())


class MoonListRenderTests(MoonDeleteTests):
    """The moon list renders the delete forms outside the bulk form (no nested <form>)."""

    def test_list_contains_delete_form_and_bulk_checkbox(self):
        self.client.force_login(self.officer)
        response = self.client.get(reverse("moondistribution:moons"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn(f'id="moon-del-{self.moon.pk}"', html)
        self.assertIn(f'form="moon-del-{self.moon.pk}"', html)
        # no field per moon: the selection travels as one CSV field (Django's field limit)
        self.assertNotIn('name="moon_ids"', html)
        # the bulk form must be closed before the delete forms start
        self.assertLess(html.index('id="bulk-form"'), html.index(f'id="moon-del-{self.moon.pk}"'))
        self.assertLess(html.index('</form>', html.index('id="bulk-form"')), html.index(f'id="moon-del-{self.moon.pk}"'))
