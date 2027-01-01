"""Forms for rounds, moons, settings and applications."""

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import WISHES_UNLIMITED, ActivityEntry, ActivityType, DistributionSettings, FleetTypeFactor, Moon, Round, RoundBonus


def distributable_moons():
    """Active moons that may go into a round (R64 excluded if the setting says so)."""
    qs = Moon.objects.filter(is_active=True)
    if DistributionSettings.get_solo().exclude_r64:
        qs = qs.exclude(rarity=Moon.Rarity.R64)
    return qs


class DateInput(forms.DateInput):
    """HTML5 date picker."""

    input_type = "date"

    def __init__(self, **kwargs):
        kwargs.setdefault("format", "%Y-%m-%d")
        super().__init__(**kwargs)


class RoundForm(forms.ModelForm):
    """Create/edit a round including its moon pool."""

    moons = forms.ModelMultipleChoiceField(
        queryset=Moon.objects.filter(is_active=True),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        help_text=_("Moons that are up for distribution in this round."),
    )

    class Meta:
        model = Round
        fields = ["name", "description", "evaluation_start", "evaluation_end", "moons"]
        widgets = {
            "evaluation_start": DateInput(),
            "evaluation_end": DateInput(),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        """Pre-select all distributable moons for a new round (no R64 if excluded)."""
        super().__init__(*args, **kwargs)
        self.fields["moons"].queryset = distributable_moons()
        if not self.instance.pk:
            self.initial.setdefault("moons", list(distributable_moons().values_list("pk", flat=True)))
        for name, field in self.fields.items():
            if name != "moons":
                field.widget.attrs.setdefault("class", "form-control")

    def clean(self):
        """Check that the activity window makes sense."""
        data = super().clean()
        ev_start, ev_end = data.get("evaluation_start"), data.get("evaluation_end")
        if ev_start and ev_end and ev_end <= ev_start:
            self.add_error("evaluation_end", _("Must be after the evaluation start."))
        return data


class MoonForm(forms.ModelForm):
    """Add/edit a moon manually (e.g. rarity, notes)."""

    class Meta:
        model = Moon
        fields = ["name", "system_name", "region_name", "owner_name", "rarity", "rental_isk", "notes", "is_active"]

    def __init__(self, *args, **kwargs):
        """Bootstrap classes for all inputs."""
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            css = "form-check-input" if name == "is_active" else ("form-select" if name == "rarity" else "form-control")
            field.widget.attrs.setdefault("class", css)


class SettingsForm(forms.ModelForm):
    """Settings page for the Mining Officer."""

    class Meta:
        model = DistributionSettings
        fields = ["alliance_id", "probation_months", "weight_pvp", "weight_fleet", "weight_members", "weight_activity",
                  "weight_intel", "weight_platforms", "default_fleet_factor", "per_member", "application_days", "max_moons_per_corp", "max_wishes", "active_days",
                  "allow_directors", "exclude_r64", "max_r32_per_corp", "max_r16_per_corp",
                  "bonus_no_moon", "bonus_no_r32"]

    def __init__(self, *args, **kwargs):
        """Bootstrap classes for all inputs."""
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            is_bool = isinstance(field, forms.BooleanField)
            field.widget.attrs.setdefault("class", "form-check-input" if is_bool else "form-control")

    def clean(self):
        """At least one criterion must have a weight > 0."""
        data = super().clean()
        weights = [data.get(f) for f in (
            "weight_pvp", "weight_members", "weight_fleet", "weight_activity", "weight_intel", "weight_platforms",
        )]
        if all(w is not None for w in weights) and sum(weights) == 0:
            raise forms.ValidationError(_("At least one weight must be greater than 0."))
        return data


class RoundBonusForm(forms.ModelForm):
    """Manual bonus/malus points for one corp in a round."""

    class Meta:
        model = RoundBonus
        fields = ["corporation", "points", "reason"]

    def __init__(self, *args, corporations=None, **kwargs):
        """Limit the corp choice to the given queryset (alliance corps)."""
        super().__init__(*args, **kwargs)
        if corporations is not None:
            self.fields["corporation"].queryset = corporations
        self.fields["corporation"].widget.attrs["class"] = "form-select form-select-sm"
        self.fields["points"].widget.attrs.update({"class": "form-control form-control-sm", "min": -100, "max": 100})
        self.fields["reason"].widget.attrs.update({"class": "form-control form-control-sm"})


class FleetTypeFactorForm(forms.ModelForm):
    """Add a fleet type factor or change the one with the same name (case is ignored)."""

    class Meta:
        model = FleetTypeFactor
        fields = ["name", "factor"]

    def __init__(self, *args, **kwargs):
        """Small inputs for the inline form on the settings page."""
        super().__init__(*args, **kwargs)
        self.fields["name"].widget.attrs.update({"class": "form-control form-control-sm", "placeholder": "Mining"})
        self.fields["factor"].widget.attrs.update({"class": "form-control form-control-sm", "step": "0.05", "min": 0, "max": 10})

    def validate_unique(self):
        """Uniqueness is handled by the view (upsert by name, case-insensitive)."""

    def clean_name(self):
        """Trim the name."""
        return self.cleaned_data["name"].strip()


class ActivityTypeForm(forms.ModelForm):
    """Add an activity type (e.g. wormhole report) or change the points of the one with the same name."""

    class Meta:
        model = ActivityType
        fields = ["name", "points"]

    def __init__(self, *args, **kwargs):
        """Small inputs for the inline form on the settings page."""
        super().__init__(*args, **kwargs)
        self.fields["name"].widget.attrs.update({"class": "form-control form-control-sm", "placeholder": "Wormhole report"})
        self.fields["points"].widget.attrs.update({"class": "form-control form-control-sm", "step": "0.1", "min": 0})

    def validate_unique(self):
        """Uniqueness is handled by the view (upsert by name, case-insensitive)."""

    def clean_name(self):
        """Trim the name."""
        return self.cleaned_data["name"].strip()


class ActivityEntryForm(forms.ModelForm):
    """Enter how many reports of one type a corp has in a round."""

    class Meta:
        model = ActivityEntry
        fields = ["corporation", "activity_type", "count", "note"]

    def __init__(self, *args, corporations=None, **kwargs):
        """Limit the corp choice to the alliance corps."""
        super().__init__(*args, **kwargs)
        if corporations is not None:
            self.fields["corporation"].queryset = corporations
        self.fields["corporation"].widget.attrs["class"] = "form-select form-select-sm"
        self.fields["activity_type"].widget.attrs["class"] = "form-select form-select-sm"
        self.fields["count"].widget.attrs.update({"class": "form-control form-control-sm", "min": 1})
        self.fields["note"].widget.attrs.update({"class": "form-control form-control-sm"})

    def validate_unique(self):
        """Uniqueness (round + corp + type) is handled by the view, which replaces an existing entry."""


def parse_selection(selected_ids, moons, max_wishes: int):
    """Ticked moons of the application form → (list of moons, list of errors).

    No priorities: every ticked moon is wanted equally. Only moons of the round pool count.
    """
    pool = {m.pk: m for m in moons}
    chosen = [pool[i] for i in dict.fromkeys(selected_ids) if i in pool]
    errors = []
    if not chosen:
        errors.append(_("Choose at least one moon."))
    elif max_wishes < WISHES_UNLIMITED and len(chosen) > max_wishes:  # no check when the limit is off
        errors.append(_("You can choose at most %(n)s moons (you ticked %(count)s).") % {
            "n": max_wishes, "count": len(chosen),
        })
    return chosen, errors
