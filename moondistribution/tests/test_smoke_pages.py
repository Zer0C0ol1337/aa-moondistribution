"""Smoke test: every officer page renders (200) with some data, so template errors show up in CI."""

from datetime import date, timedelta

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.eveonline.models import EveCharacter

from moondistribution.models import Moon, Round, Sig


class OfficerPagesSmokeTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("smoke")
        char = EveCharacter.objects.create(
            character_id=9100, character_name="smoke", corporation_id=2100,
            corporation_name="Smoke Corp", corporation_ticker="SMK",
            alliance_id=1001, alliance_name="Test Alliance", alliance_ticker="TST",
        )
        CharacterOwnership.objects.create(user=user, character=char, owner_hash="hash9100")
        user.profile.main_character = char
        user.profile.save()
        user.user_permissions.add(Permission.objects.get(codename="mining_officer", content_type__app_label="moondistribution"))
        self.user = User.objects.get(pk=user.pk)
        self.moon = Moon.objects.create(name="02V-BK VI - Moon 15", rarity="R32", is_active=True)
        self.round = Round.objects.create(
            name="Smoke round", evaluation_start=date.today() + timedelta(days=1),
            evaluation_end=date.today() + timedelta(days=8), status=Round.Status.DRAFT,
        )
        self.round.moons.add(self.moon)
        from django.contrib.auth.models import Group
        self.sig = Sig.objects.create(name="SIG smoke", group=Group.objects.create(name="SIG smoke group"))

    def test_officer_pages_render(self):
        self.client.force_login(self.user)
        urls = [
            reverse("moondistribution:index"),
            reverse("moondistribution:round_detail", args=[self.round.pk]),
            reverse("moondistribution:round_create"),
            reverse("moondistribution:round_edit", args=[self.round.pk]),
            reverse("moondistribution:moons"),
            reverse("moondistribution:moon_add"),
            reverse("moondistribution:moon_edit", args=[self.moon.pk]),
            reverse("moondistribution:corps"),
            reverse("moondistribution:settings"),
            reverse("moondistribution:guide"),
            reverse("moondistribution:sigs"),
        ]
        for url in urls:
            response = self.client.get(url, follow=False)
            self.assertIn(response.status_code, (200,), msg=f"{url} -> {response.status_code}")
