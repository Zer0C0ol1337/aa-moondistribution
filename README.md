# aa-moondistribution

**Version 0.2.7** – see [CHANGELOG](CHANGELOG.md)

Alliance Auth plugin for the periodic **moon distribution** of an alliance (e.g. every 6 months).

Corps apply with a moon wishlist, the plugin checks their activity and assigns the moons **automatically** – exactly once, when the one-week application phase ends.

UI languages: English, German, Spanish, French, Italian, Japanese, Korean, Dutch, Polish, Russian, Ukrainian and Simplified Chinese. The "How it works" guide for the corps is available in all 12 Alliance Auth languages.

## Features

- **Rounds**: when the Mining Officer opens a round, applications run for **one week** (configurable), then the round is evaluated and distributed **exactly once**; activity period defaults to the 6 months before applications close
- **Moon pool**
  - paste rows from your moon sheets (`system | planet | moon` plus category, ores with share and/or owner corp – the usual layouts are detected automatically), in-game moon scans or a simple `moon; R32` list – missing moons are created with rarity, **ore composition** and **current owner**
  - optional import of alliance refineries (Athanor/Tatara) from Corptools and of rarities from [aa-moonmining](https://gitlab.com/ErikKalkoken/aa-moonmining)
  - **region tabs** everywhere moons are listed – the region comes from the EVE map data (Corptools' eve_sde, eveuniverse as fallback)
  - filter, search, bulk edit; pools with thousands of moons are supported
  - single moons can be deleted (officers, after a confirmation); their allocations, wishes and SIG claims are removed with them
- **Probation**: corps can only apply after N months in the alliance (setting, default 3, 0 = off), counted from their last join according to the EVE alliance history; officers can make an exception per corp (page *Corps*)
- **SIG reservations**: SIGs (AA groups, e.g. G-4) claim moons for a round, a Mining Officer approves them; approved moons are not distributed (tab *SIGs*)
- **Monthly rental** per moon from the owner sheet (`… | Corp | Tax Rate 20 %`), shown next to the moons
- **Applications** by the corp CEO (directors too, if the setting *Directors may apply too* is on) – tick the wanted moons (no ranking, all count the same), changeable until the deadline
- **Excel template for corps without Auth access** (e.g. behind the Chinese firewall): officers export the round's moons with all details (English/Chinese), the CEO marks the wanted moons and sends the file back, the officer imports it (several files at once); such corps are rated by PvP and fleets only
- **"How it works" guide** for the corps in all Alliance Auth languages, always showing the current settings
- **Scoring** per corp, every criterion scaled 0–100 against the best applicant, weighted average:
  - **PvP** – ships destroyed according to zKillboard (default weight 40)
  - **Fleets** – fleet participations from aFAT or the AA built-in fleet activity tracking (default weight 35); with aFAT every FAT counts with a **factor per fleet type** (e.g. *Mining* = 0.5), set in the settings; types without a factor use the default value (1); **PAP** of the allied alliances are added 1:1 from the statistics CSV (officers upload it on the round page, once per round); only months from a corp's join on count (the CSV needs a `month` column, `YYYY-MM`); PAP are shown in their own column next to Fleets
  - **Active members** – AA users whose main is in the corp and who logged in recently (default weight 10)
  - **Activity rate** – share of all characters in the corp (EVE member count) that logged in recently; unregistered characters count as inactive (default weight 15)
  - **Intel / reports** – points for wormhole reports, intel and similar work that the officers enter per corp and round; the report types and their points are set in the settings (default weight 0 = off)
  - **Discord / Mumble linked** – players whose Alliance Auth account has a linked Discord or Mumble account (registration only, not activity); default weight 0 = off
  - all weights, the value of one FAT per fleet type and the points per report type are adjustable in the settings
  - optional: values per active member, so small active corps can compete with big ones
- **Fairness**
  - R64 moons are never distributed (setting, on by default)
  - limit of R32 (default 1) and optionally R16 moons per corp and round
  - automatic **compensation bonus** for corps that applied last round and got no moon (+15) or no R32 (+8)
  - **manual bonus/malus** per corp and round with a reason that everyone can see
- **Automatic allocation** (draft style): in score order every corp gets the best of its ticked moons that is still free (rarity, then share of the valuable ore), then the next pass starts – until every corp reached the max. moons per corp or none of its moons is free
- **Sortable tables** (Shift+click for multiple levels); rarity sorts by class, then by the share of the valuable ore
- Officers see live how many corps want each moon during the application week, and the member numbers (EVE / Auth / active / activity rate) of every applying corp
- Results page with ranking, raw values, bonuses and who got which moon; AA notification to every applicant

Activity is always attributed via the **main character** of the AA user, so alts in other corps count for the main's corp.

## Requirements

- Alliance Auth 5.2 or newer (5.x)
- *recommended:* [allianceauth-corptools](https://github.com/pvyParts/allianceauth-corp-tools) ≥ 3.4, installed together with the plugin with `pip install "aa-moondistribution[corptools] @ git+https://github.com/Zer0C0ol1337/aa-moondistribution.git"` (roles, logins, refineries, EVE map data). Without it the app still runs; the moon import, director roles and login-based activity need it.
- a fleet tracker: [aFAT](https://github.com/ppfeufer/allianceauth-afat) or `allianceauth.fleetactivitytracking` – without one the fleet criterion is 0 for everybody (system check `moondistribution.W002` warns)
- optional: [aa-moonmining](https://gitlab.com/ErikKalkoken/aa-moonmining) for automatic moon rarity

## Installation

### Docker (aa-docker)

1. Add to `conf/requirements.txt`:
   ```
   aa-moondistribution @ git+https://github.com/Zer0C0ol1337/aa-moondistribution.git
   ```
2. Add to `conf/local.py` (see [Settings](#localpy))
3. Build, start and migrate:
   ```bash
   docker compose build --no-cache
   docker compose --env-file=.env up -d --force-recreate
   docker compose exec allianceauth_gunicorn bash
   auth migrate
   exit
   ```

### Bare metal / venv

```bash
pip install git+https://github.com/Zer0C0ol1337/aa-moondistribution.git
# local.py as below, then
python manage.py migrate moondistribution
```
Restart supervisor (gunicorn, worker, beat). The app has no static files, `collectstatic` is not needed.

### local.py

```python
INSTALLED_APPS += [
    "moondistribution",
]

from celery.schedules import crontab

# daily import of the alliance refineries from Corptools (optional if you only use sheets)
CELERYBEAT_SCHEDULE["moondistribution_sync_moons"] = {
    "task": "moondistribution.tasks.sync_moons",
    "schedule": crontab(minute=15, hour=4),
}
# every 10 minutes: close rounds whose application week is over and distribute them once
CELERYBEAT_SCHEDULE["moondistribution_process_rounds"] = {
    "task": "moondistribution.tasks.process_rounds",
    "schedule": crontab(minute="*/10"),
}
```

## Permissions

| Permission | Who | What |
|---|---|---|
| `moondistribution.basic_access` | CEO group only (**not** the member state) | Menu entry, rounds and results; CEOs can apply for their corp (directors too, if enabled) |
| `moondistribution.mining_officer` | Mining Officers | Everything: rounds, moons, settings, bonuses, apply for any corp (no `basic_access` needed in addition) |

Superusers have all permissions and act as officers.

SIG leaders need no extra permission: the group leaders of an AA group that an officer added as SIG get the *SIGs* tab automatically. They still need `basic_access`, so they must be in the CEO group or get the permission some other way; members are not given it.

Members do not get access to Moon Distribution. Give `basic_access` only to the group of corporation CEOs and Co-CEOs (for example an AA group that holds the CEO and Co-CEO characters), never to the member state. Mining Officers and Leadership get `mining_officer`. Directors get no access unless you turn on *Directors may apply too* in the settings; it is off by default.

## First steps

1. **Settings** → alliance ID, probation, weights, value of one FAT per fleet type (name exactly as in aFAT), report types with points (intel / wormhole reports), limits and fairness rules
   **Corps** → check join dates (*Update join dates from ESI*) and set exceptions if needed
2. **Moons** → *Add moons / rarity from scans*: paste your moon sheets (all rows incl. header – several sheets one after another are fine), keep *Create missing moons* ticked; an owner sheet (`System | Planet | Moon | Type | Corp`) sets the current owners. The import runs in the background, you get a notification with the result.
   **SIGs** → add the AA groups that are SIGs; their **group leaders** (AA Group Management) can then claim moons for each round
3. **New round** → activity period + moon pool (per region) → optional manual bonus points → *Open for applications*
4. When the application time is over, `process_rounds` closes the round. The distribution waits until an officer presses *Approve and distribute* on the round page (after the activity data is imported, if needed). Then it runs once.
5. **Leftover moons** → after the distribution, moons that were not handed out stay on the round page under *Leftover moons*. Corps eligible for the application can request one of them; an officer approves or rejects each request there. An approved moon is assigned to the corp at once. The window stays open until the next round is opened; requests still pending then are rejected.
6. **My Moons** → after the distribution, each corp sees on *My Moons* which moons it keeps, receives or has to give up, with the other corporation and its CEO name. The receiving corp confirms a handover with *Done*; an officer can confirm any handover. The CEO name comes from Alliance Auth or, if missing there, from ESI (cached for a day).
7. **Activity period** → the round form takes the number of months of activity data (default 6), counted back from the end of applications. A distributed round can change this period; redistribute it afterwards.

## Upgrade

Docker: rebuild (`docker compose build --no-cache`), restart (`up -d --force-recreate`) and run `auth migrate`.
Bare metal: `pip install -U git+https://github.com/Zer0C0ol1337/aa-moondistribution.git`, `python manage.py migrate`, restart supervisor.
Migrations are additive – `migrate` only applies the missing ones.

## Uninstall

1. Remove all data of the app (only this app's tables):
   ```bash
   python manage.py migrate moondistribution zero        # Docker: auth migrate moondistribution zero
   ```
2. Remove `"moondistribution"` from `INSTALLED_APPS` and both `CELERYBEAT_SCHEDULE["moondistribution_…"]` entries from `local.py`, remove the line from `requirements.txt` (Docker) or `pip uninstall aa-moondistribution`.
3. Optional – remove the permissions and content types of this app only:
   ```bash
   python manage.py shell -c "from django.contrib.contenttypes.models import ContentType; ContentType.objects.filter(app_label='moondistribution').delete()"
   ```
   Don't use `remove_stale_contenttypes --include-stale-apps`, it also removes leftovers of other apps.

## Optional settings (`local.py`)

| Setting | Default | |
|---|---|---|
| `MOONDIST_APP_NAME` | `Moon Distribution` | Menu label |
| `MOONDIST_ZKILL_USER_AGENT` | plugin + contact | User-Agent for zKillboard |
| `MOONDIST_ZKILL_TIMEOUT` | `20` | Seconds per zKillboard request |
| `MOONDIST_REFINERY_TYPE_IDS` | `[35835, 35836]` | Athanor, Tatara |

## Notes

### Setup notes (Corptools and its dependencies)

Installing Corptools 3.5.x on Alliance Auth 5.5 or newer needed these pins, found during a dev installation:
- `httpx>=0.27`: Corptools uses it but does not declare it.
- `django-eveonline-sde==0.2.0`: newer releases do not match the fields Corptools expects (`name_en`).
- `django-eveuniverse==2.2.0`: version 2.0.0 and 2.1.0 require `django-esi<10`, which conflicts with Alliance Auth 5.5 and newer. Version 2.2.0 accepts `django-esi` 8 to 10.
- `modeltranslation` must come **before** all other apps in `INSTALLED_APPS` (`INSTALLED_APPS = ["modeltranslation"] + INSTALLED_APPS`), otherwise `eve_sde` fails on `name_en`.
- After installing, run `auth esde_load_sde` and `auth ct_setup` once.

### Trust and permissions

- Superusers pass every permission check (Django's `has_perm` behaviour), so they can see and change everything.
- Mining Officers decide moon assignments and bonuses. The permission `mining_officer` is therefore a trust role; give it only to people you trust with alliance rewards.
- Corporation CEOs (and directors, if enabled) can only apply for their own corporation; the app enforces this in code.
- Permissions are checked on every request against the current Alliance Auth groups. After reorganising groups or states, check who is still in the group that holds `basic_access` and `mining_officer`; removed members lose access immediately.

### External dependency: zKillboard

The PvP criterion comes from zKillboard. If zKillboard is unreachable, or answers with an error (e.g. an unknown corp id), the distribution **stops**: the round stays in status *closed* and shows the error. No moon is handed out on a missing PvP count. An officer uses *Re-run distribution* once zKillboard is back. The timeout is set by `MOONDIST_ZKILL_TIMEOUT` (default 20 seconds).

### Data protection

The app stores character names, corporation names and tickers, applications with the names of the submitting user, round results, and the optional intel/report entries with the name of the officer who entered them. Data about people without an account is limited to corporation data. Nothing is sent to third parties except the requests to zKillboard (kill numbers by corporation) and the public ESI endpoints for the alliance history (join dates of corporations) and for a CEO name that Alliance Auth does not know (cached for one day). When a user account is deleted, the entries it created (applications, bonuses, decisions, handovers) keep their data but lose the link to the account, which is cleared. Character and corporation names are kept in Alliance Auth's own tables and are removed with the account there. Retention: the last two finished rounds of each kind stay in the database (the previous round is the base of the compensation bonus, and a re-run of the last round needs it). When the next distribution is finished, the older finished rounds are deleted automatically, together with their applications, allocations and scores. TEST rounds are kept apart from live rounds: a TEST round never deletes or replaces a live round, and the live leftover window is not affected by it. Open and unfinished rounds are not touched; they can be deleted by an officer on the round page.



- **Outgoing traffic:** during a distribution the plugin calls the public zKillboard stats API once per applying corp (only corporation IDs are sent).
- **ESI:** two public endpoints, no token, no scopes. `GET /corporations/{corporation_id}/alliancehistory/` for the probation – for all alliance corps when a round is opened or an officer clicks *Update join dates from ESI*, and for the applicants right before the distribution. The calls run also when the probation is 0, because the join date limits the counted data. If ESI is down the stored date is kept; a corp without any known date is never blocked. `GET /characters/{character_id}/` for the CEO name on *My Moons* and in handovers, only when Alliance Auth has no record of that character; cached for one day.
- zKillboard stats are monthly, so the PvP window is counted in full months. If zKillboard is down, the round stops with the error (see above) – use *Re-run distribution* later. A corp with no kills at all is a real zero, not an error.
- **Join date limits the counted data:** nothing from before a corp joined the alliance counts. Fleets count from the join day on, zKillboard from the first full month after it, and PAP only from the months after it (the statistics CSV needs a `month` column, `YYYY-MM`). A corp without a known join date keeps the whole window; the round and the PAP upload show a warning. *Active members*, the *activity rate* and intel / wormhole points are not limited this way: the login data only knows the last login, and officers enter the report points for the round without dates.
- **Active members** and the **activity rate** use the Corptools login data (`last_known_login`); if there is none at all, every registered member counts as active and the activity rate is 0 for everybody. The EVE member count comes from Alliance Auth's corp data (updated daily).
- **Directors** (only relevant if *Directors may apply too* is on) are taken from the Corptools role data of active Corptools characters; role changes show up after the next Corptools update.
- The Corptools refinery import only sees corps that added a **corp token** in Corptools – otherwise use the sheet import.
- A failed distribution is not retried automatically; the round shows the error and an officer starts it again with *Re-run distribution*. *Close now & distribute* ends the application phase early.
- **Excel template:** the export contains the round's moon pool and current owners – it is meant for the CEOs of the corps. Imported applications are saved as entered by the importing officer. Uploads are limited to 5 MB per file and only accepted from officers.
- **Fleets of unregistered players:** with aFAT, fleet members without an Auth account count for their current corp; registered players count for the corp of their main.
- **Data stored:** who submitted an application (AA user), the comment, which officer set a bonus. Bonus reasons are visible to all members.
- The pages need JavaScript (as Alliance Auth itself).

## Development

Tests run in an Alliance Auth test project, see `.github/workflows/tests.yml`.
The guide templates (`templates/moondistribution/guide/<lang>.html`) are generated by `tools/generate_guide.py` – edit the texts there and run
`python tools/generate_guide.py moondistribution/templates/moondistribution/guide`.

## License

GPL-3.0

## Progress bar and test imports (officers)

- **Progress bar:** the round page shows the stage of the distribution (start, member and FAT counting, zKillboard, scoring, allocation, saving) and updates by itself every 2 seconds. It pauses while the browser tab is in the background. During the application phase it shows how much of the application window has passed. After distribution it shows 100 %.
- **Unlimited values:** the settings fields for the maximum number of wishes per corp and the maximum number of moons per corp store `32767` for "unlimited". The guide shows this as ∞.
- **Test imports (`import_stats_csv`):** runs only in the container shell, for test data. The round name must start with `TEST`; for any other round the command refuses and the distribution ignores imported statistics.

```bash
python manage.py import_stats_csv <file.csv> --prefix "TEST R"
python manage.py import_stats_csv --prefix "TEST R" --clear
```

- **PAP for a live round (`import_pap_csv`):** same data as the officer upload on the round page, for the container shell. `--round` takes the exact round name, `--replace` overwrites an earlier import of that round (all PAP of the round are replaced; corps missing from the file lose theirs), `--clear` removes it. PAP are imported once per round. A PAP cell must be a plain number with a dot (`12.5`): a decimal comma or a thousands separator is refused with an error, and so is a negative value.

```bash
python manage.py import_pap_csv <file.csv> --round "<exact round name>"
python manage.py import_pap_csv <file.csv> --round "<exact round name>" --replace
```
