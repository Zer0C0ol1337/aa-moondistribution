"""Import a statistics CSV into test rounds. The imported values replace the live values of those rounds.

Usage (inside the container):
  python manage.py import_stats_csv /tmp/stats.csv --prefix "TEST R"
  python manage.py import_stats_csv --prefix "TEST R" --clear     (removes the imported values again)

Column mapping:
  Corps of the database that are missing in the file get 0 for every value.
  pvp      = sum of kills (all months in the file)
  members  = average of pilots (all months)
  fleet    = sum of fat (all months)
  pap      = sum of pap (all months), stored separately and added to the fleet value
  activity = average over October and November of (discord_pct + mumble_pct) / 2, empty = 0
Corps with left_alliance set are skipped. Corps are matched by corp name, then by ticker.
"""
import csv
from collections import defaultdict

from allianceauth.eveonline.models import EveCorporationInfo
from django.core.management.base import BaseCommand, CommandError

from moondistribution.models import ImportedStat, PapEntry, Round

ACTIVITY_MONTHS = ("2026-10", "2026-11")  # months used for the activity (Discord/Mumble)


def _num(value):
    """Float from a CSV cell, None if empty or not a number."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class Command(BaseCommand):
    help = "Import a statistics CSV into the test rounds (replaces the live values of those rounds)."

    def add_arguments(self, parser):
        parser.add_argument("file", nargs="?", help="path to the CSV file (not needed with --clear)")
        parser.add_argument("--prefix", default="TEST R", help="import into all rounds whose name starts with this")
        parser.add_argument("--clear", action="store_true", help="remove the imported values of these rounds")

    def handle(self, *args, **opts):
        # safety: only test rounds (names starting with TEST) can receive imported statistics
        if not opts["prefix"].upper().startswith("TEST"):
            raise CommandError("The prefix must start with 'TEST' – imports are only for test rounds.")
        rounds = list(Round.objects.filter(name__istartswith=opts["prefix"]))
        if not rounds:
            raise CommandError(f"No round starts with '{opts['prefix']}'.")

        if opts["clear"]:
            deleted, _ = ImportedStat.objects.filter(round__in=rounds).delete()
            PapEntry.objects.filter(round__in=rounds).delete()
            self.stdout.write(f"{deleted} imported value(s) removed from {len(rounds)} round(s).")
            return

        if not opts["file"]:
            raise CommandError("Path to the CSV file is required.")

        with open(opts["file"], encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))

        data = defaultdict(lambda: {"kills": 0.0, "fat": 0.0, "pap": 0.0, "pilots": [], "activity": [], "left": False})
        for row in rows:
            name = (row.get("corp") or "").strip()
            if not name:
                continue
            d = data[name]
            if (row.get("left_alliance") or "").strip():
                d["left"] = True
            d["kills"] += _num(row.get("kills")) or 0.0
            d["fat"] += _num(row.get("fat")) or 0.0
            d["pap"] += _num(row.get("pap")) or 0.0
            pilots = _num(row.get("pilots"))
            if pilots is not None:
                d["pilots"].append(pilots)
            if (row.get("month") or "").strip() in ACTIVITY_MONTHS:
                mumble = _num(row.get("mumble_pct")) or 0.0
                discord = _num(row.get("discord_pct")) or 0.0
                d["activity"].append((mumble + discord) / 2)

        by_name = {c.corporation_name: c for c in EveCorporationInfo.objects.all()}
        by_ticker = {c.corporation_ticker: c for c in EveCorporationInfo.objects.all()}

        unmatched, skipped_left, matched = [], [], {}
        for name, d in data.items():
            if d["left"]:
                skipped_left.append(name)
                continue
            corp = by_name.get(name) or by_ticker.get(name)
            if corp is None:
                unmatched.append(name)
                continue
            matched[corp] = {
                "pvp": d["kills"],
                "members": sum(d["pilots"]) / len(d["pilots"]) if d["pilots"] else 0.0,
                "fleet": d["fat"],
                "activity": sum(d["activity"]) / len(d["activity"]) if d["activity"] else 0.0,
                "pap": d["pap"],
            }

        # corps of the alliance that are missing in the file get zero values (no statistics = no points)
        skipped_names = set(skipped_left)
        zero_filled = []
        for corp in EveCorporationInfo.objects.all():
            if corp in matched or corp.corporation_name in skipped_names:
                continue
            matched[corp] = {"pvp": 0.0, "members": 0.0, "fleet": 0.0, "activity": 0.0, "pap": 0.0}
            zero_filled.append(corp.corporation_name)

        for rnd in rounds:
            for corp, values in matched.items():
                pap = values.pop("pap")
                ImportedStat.objects.update_or_create(round=rnd, corporation=corp, defaults=values)
                PapEntry.objects.update_or_create(round=rnd, corporation=corp, defaults={"pap": pap})
            self.stdout.write(f"{rnd.name}: {len(matched)} corp(s) imported")

        self.stdout.write(f"Not matched to a corp (check the names): {sorted(unmatched) or 'none'}")
        self.stdout.write(f"Skipped (left alliance): {sorted(skipped_left) or 'none'}")
        self.stdout.write(f"Missing in file, set to 0: {sorted(zero_filled) or 'none'}")
