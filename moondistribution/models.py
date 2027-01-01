"""Database models for Moon Distribution."""

from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from solo.models import SingletonModel

from allianceauth.eveonline.models import EveCorporationInfo


class General(models.Model):
    """Unmanaged model that only carries the app permissions."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = (
            ("basic_access", "Can access Moon Distribution (view rounds, apply as CEO/Director)"),
            ("mining_officer", "Can manage rounds, moons and settings"),
        )


# Value of max_wishes that means "no limit" (the largest PositiveSmallIntegerField value).
WISHES_UNLIMITED = 32767


class DistributionSettings(SingletonModel):
    """Singleton with all settings that the Mining Officer can change in the UI."""

    alliance_id = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=_("EVE alliance ID whose corps may apply and whose refineries are imported."),
    )

    # Weights of the criteria – 0 disables a criterion completely
    weight_pvp = models.PositiveSmallIntegerField(default=40, validators=[MaxValueValidator(100)])
    weight_members = models.PositiveSmallIntegerField(default=10, validators=[MaxValueValidator(100)])
    weight_fleet = models.PositiveSmallIntegerField(default=35, validators=[MaxValueValidator(100)])
    weight_activity = models.PositiveSmallIntegerField(
        default=15, validators=[MaxValueValidator(100)],
        help_text=_(
            "Activity rate: share of the corp's characters (EVE member count) "
            "that logged in within the active days."
        ),
    )

    weight_platforms = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(100)],
        help_text=_(
            "Discord / Mumble linked: players whose Alliance Auth account has a linked Discord or Mumble "
            "account. Only the registration counts, not the activity."
        ),
    )

    weight_intel = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(100)],
        help_text=_(
            "Intel and wormhole reports: points entered by the Mining Officers per corp and round "
            "(value per report type is set below). 0 = off."
        ),
    )

    default_fleet_factor = models.FloatField(
        default=1.0, validators=[MinValueValidator(0), MaxValueValidator(10)],
        help_text=_(
            "Value of one FAT for every fleet type that has no factor of its own (1 = full value, 0.5 = half)."
        ),
    )

    per_member = models.BooleanField(
        default=False,
        help_text=_(
            "Divide PvP, fleet and intel values by the active members, "
            "so small but very active corps are not outranked by size alone."
        ),
    )

    # --- Fairness ---
    exclude_r64 = models.BooleanField(
        default=True, help_text=_("R64 moons are kept by the alliance and never put into a round."),
    )
    max_r32_per_corp = models.PositiveSmallIntegerField(
        null=True, blank=True, default=1,
        help_text=_("Max. R32 moons per corp and round. Empty = no limit."),
    )
    max_r16_per_corp = models.PositiveSmallIntegerField(
        null=True, blank=True, default=None,
        help_text=_("Max. R16 moons per corp and round. Empty = no limit."),
    )
    bonus_no_moon = models.PositiveSmallIntegerField(
        default=15, validators=[MaxValueValidator(100)],
        help_text=_("Bonus points if the corp applied in the previous round and got no moon at all. 0 = off."),
    )
    bonus_no_r32 = models.PositiveSmallIntegerField(
        default=8, validators=[MaxValueValidator(100)],
        help_text=_("Bonus points if the corp got moons in the previous round, but no R32. 0 = off."),
    )
    max_moons_per_corp = models.PositiveSmallIntegerField(
        default=3, validators=[MinValueValidator(1)],
        help_text=_("Maximum number of moons a single corp can receive per round."),
    )
    max_wishes = models.PositiveSmallIntegerField(
        default=WISHES_UNLIMITED, validators=[MinValueValidator(1)],
        help_text=_("Maximum number of moons a corp can put on its wishlist. 32767 = no limit."),
    )
    active_days = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(1)],
        help_text=_("A player counts as active if one of his characters logged in within this many days."),
    )
    application_days = models.PositiveSmallIntegerField(
        default=7, validators=[MinValueValidator(1)],
        help_text=_("Applications stay open this many days after a round is opened, then it is distributed once."),
    )
    probation_months = models.PositiveSmallIntegerField(
        default=3, validators=[MaxValueValidator(60)],
        help_text=_(
            "Corps may only apply after they have been in the alliance this many months "
            "(counted from their last join, EVE alliance history). 0 = off."
        ),
    )
    allow_directors = models.BooleanField(
        default=False,
        help_text=_("Besides the CEO, also directors (Corptools role data) may apply for their corp."),
    )

    class Meta:
        default_permissions = ()
        verbose_name = _("settings")
        verbose_name_plural = _("settings")

    def __str__(self):
        return "Moon Distribution Settings"

    @property
    def rarity_limits(self) -> dict:
        """Per-corp limits by rarity – only rarities with a limit are included (None = unlimited)."""
        limits = {}
        if self.max_r32_per_corp is not None:
            limits["R32"] = self.max_r32_per_corp
        if self.max_r16_per_corp is not None:
            limits["R16"] = self.max_r16_per_corp
        return limits

    @property
    def weights(self) -> dict:
        """Weights as dict, keyed like the score fields."""
        return {
            "pvp": self.weight_pvp,
            "members": self.weight_members,
            "fleet": self.weight_fleet,
            "activity": self.weight_activity,
            "intel": self.weight_intel,
            "platforms": self.weight_platforms,
        }


class Moon(models.Model):
    """A moon with an alliance refinery – imported from Corptools or added manually."""

    class Rarity(models.TextChoices):
        UNKNOWN = "", _("unknown")
        R4 = "R4", "R4"
        R8 = "R8", "R8"
        R16 = "R16", "R16"
        R32 = "R32", "R32"
        R64 = "R64", "R64"

    name = models.CharField(max_length=150, help_text=_("Moon name, e.g. 'R-ARKN VII - Moon 3'"))
    system_name = models.CharField(max_length=100, blank=True, default="")
    region_name = models.CharField(
        max_length=100, blank=True, default="",
        help_text=_("Filled automatically from the EVE map data (SDE) – used for the region tabs."),
    )
    structure_id = models.BigIntegerField(
        null=True, blank=True, unique=True,
        help_text=_("Refinery structure ID (set automatically by the Corptools import)."),
    )
    structure_name = models.CharField(max_length=150, blank=True, default="")
    owner_corporation = models.ForeignKey(
        EveCorporationInfo, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text=_("Corp that currently owns the moon (alliance corp known in AA)."),
    )
    owner_name = models.CharField(
        max_length=150, blank=True, default="",
        help_text=_("Owner as written in the sheet – kept even if the corp is not known in AA."),
    )
    rarity = models.CharField(max_length=3, choices=Rarity.choices, blank=True, default="")
    composition = models.JSONField(
        default=list, blank=True,
        help_text=_("Ore composition, e.g. [{'ore': 'Zircon', 'percent': 24.5}, ...] – filled by the scan/sheet import."),
    )
    notes = models.CharField(max_length=255, blank=True, default="")
    rental_isk = models.PositiveBigIntegerField(
        null=True, blank=True,
        help_text=_("Monthly rental of the moon in ISK (from the owner sheet), shown with the moon."),
    )
    is_active = models.BooleanField(
        default=True, help_text=_("Inactive moons are not added to new rounds."),
    )
    last_seen = models.DateTimeField(null=True, blank=True, help_text=_("Last seen in Corptools import."))

    class Meta:
        default_permissions = ()
        ordering = ["region_name", "system_name", "name"]

    def __str__(self):
        return self.name

    @property
    def composition_display(self) -> list:
        """Composition with rarity per ore, best ore first – used by the templates."""
        from .rarity import RARITY_ORDER, ore_rarity

        rows = [{**c, "rarity": ore_rarity(c.get("ore", ""))} for c in (self.composition or [])]
        return sorted(rows, key=lambda r: (-RARITY_ORDER.get(r["rarity"], 0), -(r.get("percent") or 0)))

    @property
    def owner_display(self) -> str:
        """Owner corp name: the AA corp if linked, otherwise the name from the sheet."""
        if self.owner_corporation_id:
            return self.owner_corporation.corporation_name
        return self.owner_name

    @property
    def rental_display(self) -> str:
        """Monthly rental in EVE notation: '180M', '1.1B' (empty if unknown)."""
        if not self.rental_isk:
            return ""
        if self.rental_isk >= 1_000_000_000:
            return f"{self.rental_isk / 1_000_000_000:.2f}".rstrip("0").rstrip(".") + "B"
        return f"{self.rental_isk / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"

    @property
    def best_share(self):
        """Share (%) of the valuable ore: best ore of the moon's own rarity class, else the rarest ore,
        else the % from the simple sheet note ('28 %'). None if unknown."""
        rows = self.composition_display
        own = [r.get("percent") for r in rows if r["rarity"] == self.rarity and r.get("percent") is not None]
        if own:
            return max(own)
        if rows and rows[0].get("percent") is not None:
            return rows[0]["percent"]
        note = (self.notes or "").strip()
        if note.endswith("%"):
            try:
                return float(note.rstrip("% ").replace(",", "."))
            except ValueError:
                return None
        return None

    @property
    def rarity_sort(self) -> float:
        """Sort key 'rarity, then best share': R32 with 59.9 % → 32059.9 (used by the sortable tables)."""
        from .rarity import RARITY_ORDER

        return RARITY_ORDER.get(self.rarity, 0) * 1000 + (self.best_share or 0)


class Round(models.Model):
    """One distribution round (usually every 6 months)."""

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        OPEN = "open", _("Applications open")
        CLOSED = "closed", _("Closed – waiting for evaluation")
        DONE = "done", _("Distributed")

    name = models.CharField(max_length=100, help_text=_("e.g. 'Moon Distribution H1/2027'"))
    description = models.TextField(blank=True, default="")
    application_start = models.DateTimeField(
        null=True, blank=True, help_text=_("Set automatically when the round is opened."),
    )
    application_end = models.DateTimeField(
        null=True, blank=True,
        help_text=_("Set automatically when the round is opened; the round is distributed once at this time."),
    )
    evaluation_start = models.DateField(help_text=_("Start of the activity period that is checked."))
    evaluation_end = models.DateField(help_text=_("End of the activity period that is checked."))
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    # set by an officer: a closed round is distributed only after this approval (data import first)
    distribution_approved = models.BooleanField(
        default=False, help_text=_("Set by an officer. The round is distributed only after this approval."),
    )
    moons = models.ManyToManyField(Moon, related_name="rounds", blank=True)
    progress_percent = models.PositiveSmallIntegerField(
        default=0, help_text=_("Progress of the running distribution in percent."),
    )
    progress_label = models.CharField(max_length=120, blank=True, default="")

    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    distributed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")

    # Snapshot of the settings used for the evaluation, so later changes don't alter old results
    settings_snapshot = models.JSONField(default=dict, blank=True)

    class Meta:
        default_permissions = ()
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    @property
    def is_open(self) -> bool:
        """True while corps may submit or change applications."""
        if self.status != self.Status.OPEN or not self.application_start or not self.application_end:
            return False
        return self.application_start <= timezone.now() < self.application_end

    @staticmethod
    def default_evaluation_window(application_end) -> tuple:
        """Default activity window: the 6 months before applications close."""
        end = application_end.date() if hasattr(application_end, "date") else application_end
        start = end - timedelta(days=182)
        return start, end


class PapEntry(models.Model):
    """PAP (fleet points of the allied alliances) for one corp and round. Added to the fleet value of the round,
    for test and live rounds alike. Imported from a statistics CSV with import_pap_csv."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="pap_entries")
    corporation = models.ForeignKey(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")
    pap = models.FloatField(default=0)  # sum of the PAP in the imported file, weight 1:1 with FAT

    class Meta:
        default_permissions = ()
        unique_together = ("round", "corporation")


class ImportedStat(models.Model):
    """Statistics imported from a CSV for one round. If a corp has an entry, these values replace its live values."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="imported_stats")
    corporation = models.ForeignKey(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")
    pvp = models.FloatField(default=0)        # kills in the period
    members = models.FloatField(default=0)    # average number of pilots
    fleet = models.FloatField(default=0)      # FAT in the period (factor 1.0)
    activity = models.FloatField(default=0)   # average share of Discord/Mumble linkage in percent

    class Meta:
        default_permissions = ()
        unique_together = ("round", "corporation")


class Application(models.Model):
    """Application of one corp for one round."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="applications")
    corporation = models.ForeignKey(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")
    submitted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    comment = models.TextField(blank=True, default="")
    entered_by_officer = models.BooleanField(
        default=False,
        help_text=_(
            "Entered by a Mining Officer (Excel template or 'apply for corp'), not by the corp itself. "
            "If the corp has no player in the Auth, it is rated by PvP and fleets only."
        ),
    )

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["round", "corporation"], name="moondist_one_application_per_corp"),
        ]
        ordering = ["submitted_at"]

    def __str__(self):
        return f"{self.corporation} – {self.round}"


class ApplicationWish(models.Model):
    """One moon on the wishlist of an application. All wishes are equal (priority 1); the field is kept
    so a ranking could be added again later."""

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="wishes")
    moon = models.ForeignKey(Moon, on_delete=models.CASCADE, related_name="+")
    priority = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["application", "moon"], name="moondist_wish_unique_moon"),
        ]
        ordering = ["priority"]

    def __str__(self):
        return f"{self.application.corporation} #{self.priority}: {self.moon}"


class RoundBonus(models.Model):
    """Manual bonus (or malus) points for a corp in a round, with a reason that everyone can see."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="bonuses")
    corporation = models.ForeignKey(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")
    points = models.SmallIntegerField(validators=[MinValueValidator(-100), MaxValueValidator(100)])
    reason = models.CharField(max_length=255)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["round", "corporation"], name="moondist_one_bonus_per_corp"),
        ]
        ordering = ["corporation__corporation_name"]

    def __str__(self):
        return f"{self.corporation}: {self.points:+d}"


class FleetTypeFactor(models.Model):
    """Value of one FAT for a fleet type (name as set in aFAT), e.g. Mining = 0.5."""

    name = models.CharField(max_length=254, unique=True, help_text=_("Fleet type exactly as in aFAT (case is ignored)."))
    factor = models.FloatField(
        validators=[MinValueValidator(0), MaxValueValidator(10)],
        help_text=_("Value of one FAT of this type: 1 = full, 0.5 = half, 2 = double, 0 = does not count."),
    )

    class Meta:
        default_permissions = ()
        ordering = ["name"]

    def __str__(self):
        return f"{self.name}: x{self.factor:g}"


class ActivityType(models.Model):
    """A kind of activity the officers enter by hand (e.g. wormhole report, intel) with its point value."""

    name = models.CharField(max_length=100, unique=True)
    points = models.FloatField(
        validators=[MinValueValidator(0), MaxValueValidator(1000)],
        help_text=_("Points for one entry of this type."),
    )

    class Meta:
        default_permissions = ()
        ordering = ["name"]

    def __str__(self):
        return f"{self.name}: {self.points:g}"


class ActivityEntry(models.Model):
    """How many entries of one activity type a corp has in a round (officer input, counts as 'intel' criterion)."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="activity_entries")
    corporation = models.ForeignKey(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")
    activity_type = models.ForeignKey(ActivityType, on_delete=models.CASCADE, related_name="entries")
    count = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(100000)])
    note = models.CharField(max_length=255, blank=True, default="")
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["round", "corporation", "activity_type"], name="moondist_one_entry_per_type",
            ),
        ]
        ordering = ["corporation__corporation_name", "activity_type__name"]

    @property
    def points(self) -> float:
        """Points of this entry (count x points of the type)."""
        return self.count * self.activity_type.points

    def __str__(self):
        return f"{self.corporation}: {self.count} x {self.activity_type.name}"


class CorporationScore(models.Model):
    """Collected activity and calculated score of an applying corp in a round."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="scores")
    corporation = models.ForeignKey(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")

    # Raw values
    pvp_kills = models.PositiveIntegerField(default=0)
    members_total = models.PositiveIntegerField(default=0)
    members_active = models.PositiveIntegerField(default=0)
    members_ingame = models.PositiveIntegerField(default=0, help_text=_("Member count according to EVE."))
    chars_active = models.PositiveIntegerField(
        default=0, help_text=_("Characters in the corp that logged in within the active days."),
    )
    activity_rate = models.FloatField(default=0, help_text=_("Active characters / EVE member count in %."))
    fleet_participations = models.FloatField(
        default=0, help_text=_("Fleet participations, each FAT weighted with the factor of its fleet type."),
    )
    pap_participations = models.FloatField(
        default=0, help_text=_("PAP of the allied alliances, already included in the fleet participations."),
    )
    intel_points = models.FloatField(default=0, help_text=_("Intel / wormhole report points entered for the round."))
    platforms_linked = models.PositiveIntegerField(
        default=0, help_text=_("Players with a linked Discord or Mumble account."),
    )

    @property
    def fat_participations(self):
        """FAT only: the fleet value without the imported PAP (both are stored in fleet_participations)."""
        return self.fleet_participations - self.pap_participations

    # Normalised sub-scores 0–100
    score_pvp = models.FloatField(default=0)
    score_members = models.FloatField(default=0)
    score_fleet = models.FloatField(default=0)
    score_activity = models.FloatField(default=0)
    score_intel = models.FloatField(default=0)
    score_platforms = models.FloatField(default=0)

    base_score = models.FloatField(default=0, help_text=_("Weighted activity score before bonuses."))
    bonus_auto = models.FloatField(default=0, help_text=_("Compensation for a bad result in the previous round."))
    bonus_manual = models.FloatField(default=0, help_text=_("Bonus set by the Mining Officer."))
    bonus_note = models.CharField(max_length=500, blank=True, default="")
    total_score = models.FloatField(default=0)
    rank = models.PositiveSmallIntegerField(default=0)
    pvp_error = models.BooleanField(default=False, help_text=_("zKillboard could not be reached."))
    no_auth_data = models.BooleanField(
        default=False, help_text=_("No Auth access: active members and activity rate were not rated."),
    )

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["round", "corporation"], name="moondist_one_score_per_corp"),
        ]
        ordering = ["rank"]

    def __str__(self):
        return f"{self.corporation}: {self.total_score:.1f}"


class Allocation(models.Model):
    """Result: which corp got which moon in a round."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="allocations")
    moon = models.ForeignKey(Moon, on_delete=models.CASCADE, related_name="allocations")
    corporation = models.ForeignKey(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")
    wish_priority = models.PositiveSmallIntegerField(help_text=_("Which wish of the corp this was."))
    pick_number = models.PositiveSmallIntegerField(help_text=_("Order in which the moon was assigned."))

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["round", "moon"], name="moondist_moon_once_per_round"),
        ]
        ordering = ["pick_number"]

    def __str__(self):
        return f"{self.moon} → {self.corporation}"


class CorporationProbation(models.Model):
    """Alliance join date of a corp (from the EVE alliance history) and a manual exception from the probation."""

    corporation = models.OneToOneField(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")
    joined_at = models.DateTimeField(
        null=True, blank=True, help_text=_("Start of the current alliance membership according to ESI."),
    )
    checked_at = models.DateTimeField(null=True, blank=True, help_text=_("Last successful ESI check."))
    exempt = models.BooleanField(
        default=False, help_text=_("Exception: the corp may apply although it is still in its probation."),
    )
    exempt_reason = models.CharField(max_length=255, blank=True, default="")
    exempt_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        default_permissions = ()
        verbose_name = _("corp probation")
        verbose_name_plural = _("corp probations")

    def __str__(self):
        return f"{self.corporation} – joined {self.joined_at:%Y-%m-%d}" if self.joined_at else str(self.corporation)


class Sig(models.Model):
    """A SIG of the alliance (e.g. G-4) – an AA group whose group leaders may claim moons before a round."""

    # deleting the AA group deletes the SIG and its claims (intended)
    group = models.OneToOneField(Group, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=100, help_text=_("Display name, e.g. 'SIG G-4'."))
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        ordering = ["name"]
        verbose_name = _("SIG")
        verbose_name_plural = _("SIGs")

    def __str__(self):
        return self.name

    def leaders(self):
        """AA users that lead this SIG: group leaders of the AA group (directly or via a leader group)."""
        from allianceauth.groupmanagement.models import AuthGroup

        auth_group = AuthGroup.objects.filter(group=self.group).first()
        if auth_group is None:
            return User.objects.none()
        # AA's group_leaders points to its User proxy model – compare by primary key
        leader_ids = list(auth_group.group_leaders.values_list("pk", flat=True))
        leader_group_ids = list(auth_group.group_leader_groups.values_list("pk", flat=True))
        return User.objects.filter(
            models.Q(pk__in=leader_ids) | models.Q(groups__pk__in=leader_group_ids)
        ).distinct()


class SigClaim(models.Model):
    """A SIG reserves a moon for one round – after an officer approved it, the moon is not distributed."""

    class Status(models.TextChoices):
        PENDING = "pending", _("waiting for approval")
        APPROVED = "approved", _("approved")
        REJECTED = "rejected", _("rejected")

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="sig_claims")
    sig = models.ForeignKey(Sig, on_delete=models.CASCADE, related_name="claims")
    moon = models.ForeignKey(Moon, on_delete=models.CASCADE, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reason = models.CharField(max_length=255, blank=True, default="", help_text=_("Why the SIG needs the moon."))
    requested_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decided_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decision_note = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        default_permissions = ()
        ordering = ["created_at"]
        constraints = [
            # one claim per moon and round (a rejected claim can be withdrawn so another SIG can claim)
            models.UniqueConstraint(fields=["round", "moon"], name="moondist_one_sig_claim_per_moon"),
        ]
        verbose_name = _("SIG claim")
        verbose_name_plural = _("SIG claims")

    def __str__(self):
        return f"{self.sig} – {self.moon} ({self.round})"



def is_test_round(round_obj) -> bool:
    """TEST rounds (name starts with 'TEST') are for trying out a distribution; they never replace live results."""
    return round_obj.name.upper().startswith("TEST")


def same_kind_rounds(queryset, round_obj):
    """Limit rounds to the kind of round_obj: TEST rounds only see TEST rounds, live rounds only live rounds."""
    if is_test_round(round_obj):
        return queryset.filter(name__istartswith="TEST")
    return queryset.exclude(name__istartswith="TEST")


class LeftoverClaim(models.Model):
    """A corp asks for a moon that was not distributed in the last round. An officer approves it, then the moon is assigned."""

    class Status(models.TextChoices):
        PENDING = "pending", _("waiting for approval")
        APPROVED = "approved", _("approved")
        REJECTED = "rejected", _("rejected")

    # the distributed round the moon was left over in
    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="leftover_claims")
    moon = models.ForeignKey(Moon, on_delete=models.CASCADE, related_name="+")
    corporation = models.ForeignKey(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    requested_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decided_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decision_note = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        default_permissions = ()
        ordering = ["created_at"]
        constraints = [
            # a leftover moon is assigned at most once
            models.UniqueConstraint(
                fields=["moon"], condition=models.Q(status="approved"),
                name="moondist_one_approved_leftover_per_moon",
            ),
            # a corp has at most one open request per moon
            models.UniqueConstraint(
                fields=["moon", "corporation"], condition=models.Q(status="pending"),
                name="moondist_one_pending_leftover_per_corp",
            ),
        ]
        verbose_name = _("leftover claim")
        verbose_name_plural = _("leftover claims")

    def __str__(self):
        return f"{self.corporation} – {self.moon} ({self.round})"


class MoonHandover(models.Model):
    """A receiving corp confirmed that a moon was handed over to it (the new owner)."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="handovers")
    moon = models.ForeignKey(Moon, on_delete=models.CASCADE, related_name="+")
    corporation = models.ForeignKey(EveCorporationInfo, on_delete=models.CASCADE, related_name="+")
    confirmed_at = models.DateTimeField(default=timezone.now)
    confirmed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = _("moon handover")
        constraints = [
            models.UniqueConstraint(fields=["round", "moon"], name="moondist_handover_once_per_moon"),
        ]

    def __str__(self) -> str:
        return f"{self.moon} → {self.corporation} ({self.round})"
