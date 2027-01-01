"""Import the PAP of a statistics CSV into one round from the command line (same as the officer upload).

Usage (inside the container):
  python manage.py import_pap_csv /tmp/stats.csv --round "Moon Distribution H2/2026"
  python manage.py import_pap_csv /tmp/stats.csv --round "Moon Distribution H2/2026" --replace
  python manage.py import_pap_csv --round "Moon Distribution H2/2026" --clear
"""
from django.core.management.base import BaseCommand, CommandError

from moondistribution.models import PapEntry, Round
from moondistribution.pap_import import PapImportError, import_pap


class Command(BaseCommand):
    help = "Import the PAP of a statistics CSV into one round (added to the fleet value)."

    def add_arguments(self, parser):
        parser.add_argument("file", nargs="?", help="path to the CSV file (not needed with --clear)")
        parser.add_argument("--round", required=True, help="exact name of the round")
        parser.add_argument("--replace", action="store_true", help="overwrite PAP that were imported before")
        parser.add_argument("--clear", action="store_true", help="remove the imported PAP of the round")

    def handle(self, *args, **opts):
        try:
            rnd = Round.objects.get(name=opts["round"])
        except Round.DoesNotExist:
            raise CommandError(f"No round named '{opts['round']}' (exact name required).")

        if opts["clear"]:
            deleted, _ = PapEntry.objects.filter(round=rnd).delete()
            self.stdout.write(f"{deleted} PAP entr(y/ies) removed from {rnd.name}.")
            return
        if not opts["file"]:
            raise CommandError("Path to the CSV file is required.")

        try:
            with open(opts["file"], encoding="utf-8-sig", newline="") as fh:
                res = import_pap(rnd, fh, replace=opts["replace"])
        except PapImportError as exc:
            raise CommandError(str(exc))
        self.stdout.write(f"{rnd.name}: PAP of {res['saved']} corp(s) imported.")
        self.stdout.write(f"Not matched to a corp (check the names): {res['unmatched'] or 'none'}")
        self.stdout.write(f"Skipped (left alliance): {res['left'] or 'none'}")
