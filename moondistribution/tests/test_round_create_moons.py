"""Creating a round with moons from the form (moon_ids field) keeps the moons."""

from datetime import timedelta

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.eveonline.models import EveCharacter

from moondistribution.models import Moon, Round


class RoundCreateMoonsTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("officer2")
        char = EveCharacter.objects.create(
            character_id=9002, character_name="officer2", corporation_id=2002,
            corporation_name="Officer Corp 2", corporation_ticker="OF2",
            alliance_id=1001, alliance_name="Test Alliance", alliance_ticker="TST",
        )
        CharacterOwnership.objects.create(user=user, character=char, owner_hash="hash9002")
        user.profile.main_character = char
        user.profile.save()
        user.user_permissions.add(Permission.objects.get(codename="mining_officer", content_type__app_label="moondistribution"))
        self.officer = User.objects.get(pk=user.pk)
        self.moon = Moon.objects.create(name="02V-BK VI - Moon 15", is_active=True)

    def test_round_keeps_selected_moons(self):
        self.client.force_login(self.officer)
        start = timezone.now() + timedelta(days=1)
        response = self.client.post(reverse("moondistribution:round_create"), {
            "name": "Test round",
            "description": "",
            "evaluation_start": start.strftime("%Y-%m-%d"),
            "evaluation_end": (start + timedelta(days=7)).strftime("%Y-%m-%d"),
            "moon_ids": str(self.moon.pk),
        })
        self.assertEqual(response.status_code, 302)
        round_obj = Round.objects.get(name="Test round")
        self.assertEqual(list(round_obj.moons.values_list("pk", flat=True)), [self.moon.pk])


class InlineScriptRenderTests(RoundCreateMoonsTests):
    """The submit handlers of the forms must be inside a <script> tag, otherwise the browser never runs them."""

    def _html_of(self, url_name, *args):
        self.client.force_login(self.officer)
        return self.client.get(reverse(url_name, args=args)).content.decode()

    def _assert_handler_in_script(self, html, marker):
        self.assertIn(marker, html)
        self.assertLess(html.rindex("<script>", 0, html.index(marker)), html.index(marker))

    def test_round_form_handler_is_inside_script(self):
        html = self._html_of("moondistribution:round_create")
        self._assert_handler_in_script(html, 'getElementById("round-form").addEventListener')

    def test_moon_list_handler_is_inside_script(self):
        html = self._html_of("moondistribution:moons")
        self._assert_handler_in_script(html, 'getElementById("bulk-form").addEventListener')
