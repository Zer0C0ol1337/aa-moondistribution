# Changelog

## [0.2.8] - 2027-01-02

### Fixed

- **Redistribute needs approval.** Redistributing a finished round started the distribution at once, even when the round was not approved again. Now every redistribution clears the earlier approval, sends the round back to *closed*, and waits for *Approve and distribute*. Nothing starts before that.
- **Redistribute during a running distribution** is refused with a message instead of starting a second run.

## [0.2.7] - 2027-01-01

### Changed

- **Admin: round status is read-only.** Status, approval and run results of a round can only change through the round page, so the distribution rules cannot be bypassed in the admin.

### Fixed

- **README.** The ESI list names the CEO-name endpoint too, and the data protection section names it and describes what happens when an account is deleted.
- **Docstring of `probation.py`** no longer says that no request calls ESI; the one exception is named.

## [0.2.6] - 2027-01-01

### Changed

- **Corps that are no longer in the alliance take no part.** If ESI shows that an applicant is not in the alliance, the corp is left out of the round before the distribution, with a notice to its applicant and a note in the round. The answer is stored, so the corp stays out even if ESI fails later. Before, a corp without a known join date had all months counted.
- **zKillboard errors stop the round.** If zKillboard is unreachable, or an answer contains an error (e.g. an unknown corp id), the distribution no longer continues with PvP 0. The round stays in status *closed* with the error; an officer re-runs it when zKillboard is back. An answer without monthly data and without an error counts as zero kills.
- **Last two finished rounds per kind are kept** (was: only the previous one), so a re-run keeps the compensation bonus of the round before.

### Fixed

- Moons without a known rarity are not distributed (they were before). The reason shows in the round.
- Review follow-ups: the moon sync reports every error to the officer (not only "no Corptools data"); the application deadline is read as EVE time whatever the server zone; at most 50 templates per import; a moon listed twice in one paste is reported instead of silently overwritten; the PAP upload no longer calls ESI per corp; My Moons and the leftover window use the same round; applications lock the round row (no gap-lock error on the first two applications); a SIG decision on a claim that was replaced meanwhile no longer writes it back; the reasons "not granted" use the settings and SIG reservations of the distribution.
- Excel template: the moon sheet is found even if the tabs were reordered, the header row is searched, and a re-import keeps the submitter and the rating of an application the corp already sent.
- A plain number in the percent columns is a percentage (“1” = 1 %); only a decimal such as “0.30” is read as a scan fraction.
- The status badge of a round shows *Distribution running* while an approved distribution runs.
- The banner of a closed round says *waiting for your approval* until the distribution is approved, and the *Re-run distribution* button is hidden while a distribution runs.
- A distribution of a TEST round no longer deletes the live round (TEST and live rounds are kept apart for retention, the previous round and the leftover window).
- Re-running a distribution keeps the compensation bonus: the previous round is still there, because the last two finished rounds of each kind are kept.
- Re-running a distribution keeps approved leftover moons with their corp; they are assigned again after the normal picks.
- A moon that a sync finds again (same name, other spelling, or pasted from a sheet) is updated, not duplicated; its rarity (e.g. R64 from the sheet) is kept.
- A moon can be in only one open or closed round at a time; the round form says which round holds it.
- PAP import: a decimal comma (`12,5`), a thousands separator or a negative value is an error instead of being stored as 0 or as a wrong number; a file in Windows-1252 no longer causes an error page.
- A SIG claim on a moon that another SIG already has is refused; a rejected claim releases the moon for other SIGs.
- The SIG page lists rounds that are closed and waiting for the distribution (they disappeared before); distributed rounds are still not listed.
- Saving the SIG claims form no longer removes an approved claim (also when its moon left the pool); only pending ones are withdrawn.
- A join date that ESI does not return (no alliance history entry) keeps the stored one instead of clearing the probation.
- A re-run that can't be queued goes back to the previous round status instead of waiting in *closed* forever.
- Requesters of open leftover moons are told when a new round opens and their request is closed.
- A moon that stays with its own corporation has no handover to confirm; the confirmation is refused.
- Approving a leftover moon is refused while a SIG claims it; the round is locked during the approval, so two approvals can't take the same pick number.
- A new distribution removes the handover confirmations of the previous one.
- Saving a round keeps the moons it contains that the form does not offer (e.g. moons not distributable), instead of dropping them and their wishes.
- The guide generator (`tools/generate_guide.py`) produces the guides of all 12 languages unchanged, including the PAP note in the fleets row.
- PAP overwrite replaces all PAP of the round: a corp missing from the new file loses its old PAP (before: only the corps in the file were replaced).
- Non-numeric IDs in the bonus, activity and SIG forms show a message instead of an error page.
- The raw zKillboard error text in the round progress is shown to officers only.
- Corps that the probation kept out of the previous round get no compensation bonus in the next round.
- The confirmation dialogs of the round pages work with apostrophes in the translation (e.g. French).
- README: the Corptools install line now uses a Git URL, the package is not on PyPI.

## [0.2.5] - 2026-12-31

### Fixed

- CEO names in My Moons are resolved from ESI again (the ESI client now includes the character operation).

### Added

- **My Moons.** New page for the corps: per moon the corp keeps, receives or has to give up in the latest distributed round, with the other corporation and its CEO name, and copy buttons. A receiving corp confirms a handover with *Done*. Migration `0022` (table `MoonHandover`).
- **My Moons tab.** The page is a tab in the top navigation next to *Rounds*. An alliance officer sees all alliance corporations there.
- **Approval before distribution.** A round whose applications have closed waits in status *closed* until an officer presses *Approve and distribute*. Only then the distribution runs. Migration `0023` (field `distribution_approved`). The round page says so while the round waits.
- **Activity period in months.** The round form asks for the number of months of activity data (default 6, 1 to 24), counted back from the end of applications. Start and end dates are derived from it.
- **Fixed end of applications.** Opening a round can take a date and time. Without one the configured number of days applies.
- **Requested but not granted.** Distributed rounds list every wish that was not granted, with the reason.
- Sections of the round page fold when their headline is clicked.

### Changed

- Only data from a corp's join date on counts: fleets from the join day, zKillboard from the first full month after it, PAP only from the months after it. Corps without a known join date keep the whole window and are reported. The PAP CSV needs a `month` column.
- The join dates of the applicants are refreshed before every distribution, also when the probation is 0.
- A distributed round can still change its activity period. Redistribute it afterwards to apply the new window.
- Closing a round early names the consequence in the confirmation: distribution starts at once.
- *Close applications now* no longer starts the distribution. It only closes the applications; the approval starts the distribution.
- PAP can be imported into a distributed round too. The round then needs a redistribution to apply the new PAP.
- Officers can confirm any handover with *Done*, not only the receiving corporation.
- *Redistribute* is refused for a closed round that is not approved yet.
- When moons leave the round pool after applications, the affected applicants get a notification with the moon names. Their wishes for those moons are removed as before.

## [0.2.4] - 2026-12-17

### Added

- **Leftover moons.** Moons a distribution did not hand out stay on the round page as *Leftover moons* until the next round is opened. Corps that are eligible for the application (same probation rule) can request one of them; an officer approves or rejects each request on the round page. An approved moon is assigned to the corp at once and shows in the round's moon list. Requests still open when the next round opens are rejected automatically. Migration `0021` (table `LeftoverClaim`).
- Translations of all plugin pages for Russian, Ukrainian, French, Spanish, Italian, Dutch, Polish, Japanese, Korean and Simplified Chinese, next to the German one. Every user sees the plugin in the language chosen in Alliance Auth; no switch is needed.

### Changed

- **Moon wishes without limit.** The wish limit (*Max. wishes per application*) defaults to 32767, which means no limit. Existing settings are switched to no limit by migration `0020`. A real limit still works below 32767. The application page shows ∞ for no limit.

## [0.2.3] - 2026-12-16

### Added

- **PAP** (fleet points of the allied alliances) count in the fleet criterion, 1:1 with FAT. Officers upload the statistics CSV (`pap` column) on the round page (**PAP (statistics CSV)**), for live and test rounds. Import once per round; the box *overwrite PAP imported before* replaces them. Live FAT and all other values are not changed. The same import is available as `import_pap_csv --round "<exact round name>"`.
- Migration `0018` (table `PapEntry`).
- Round page, score table: **PAP** is a separate column right next to **Fleets** (FAT only). Migration `0019` adds `pap_participations` to the scores; scores of already distributed rounds show the PAP after the next distribution.
- Guide: the fleet criterion explains that PAP count 1:1 with FAT, in all 12 languages. The settings show the hint *FAT and PAP together.* (German translation included).
- README: the command `import_pap_csv` for a live round is documented.

### Changed

- The test import `import_stats_csv` keeps FAT as fleet value and stores the PAP of the file as well (same `PapEntry`), so test rounds match live rounds.

### Fixed

- If the task queue (Celery broker) is unreachable when a round closes, the round is opened again and the next run of the automatic task queues the distribution (before, the round stayed closed and was never distributed).

## [0.2.2] - 2026-12-15

### Fixed

- Round form, moon list, application form and SIG claim: the templates put their own `<script>` tags inside the `extra_script` block. Alliance Auth already wraps that block in `<script>`, and the base template added a third one. The browser stopped at the nested tag ("Unexpected token '<'"), so the moon selection was never sent and rounds were created without moons. The nested tags are removed; a test prevents them from coming back.
- Moon list: the delete button was placed inside the bulk form (nested forms), so it submitted the bulk form instead of deleting the moon.
- Moon list: deactivating many moons at once returned "Bad Request" (too many form fields). Each checkbox no longer carries its own field name; the selection is sent as one field.
- Excel import: the round ID in the hidden `meta` sheet is compared as a number. Google Sheets saves 109 as `109.0`, which was rejected as "template of another round".
- Moon list: Shift+click on sortable column headers (several sort levels) no longer selects the header text.

## [0.2.1] - 2026-12-15

### Fixed

- Corptools moon import: the refinery's nearest celestial was taken as the moon name without checking it. Stargates ("Stargate (O4T-Z5)") and planets were imported as moons. Now only names of the form "PLANET - Moon N" are imported.
- Duplicate moons: two refineries that resolve to the same moon name create one moon, not two.
- Existing imports with non-moon names are set to inactive (not deleted), so allocations and history stay intact.

### Added

- Moons can be deleted from the moon list (officers only, with confirmation). Their allocations are removed with them.

## [0.2.0] - 2026-12-13

### Fixed

- Probation check: ESI answers "304 Not Modified" when the alliance history did not change. That was treated as an error, so the join date of the corp was lost. Now the stored join date stays and only the check time is refreshed.
- Progress bar and sortable tables on the round pages: the progress script runs after the page is loaded, and the sort script is wrapped in its `<script>` tag.
- Allocation: a corp now takes its best still-free moon by rarity (R32, R16, R8, R4) before the wish priority. Before, the first wish decided, so a corp with an R8 on priority 1 got the R8 even if an R32 was on its list. The README already described this rule. Priority only decides within the same rarity.

### Added

- Progress bar on the round page: shows the stage of the distribution (start, member and FAT counting, zKillboard, scoring, allocation, saving) and updates by itself every 2 seconds. During the application phase it shows how much of the window has passed. Migration `0015`, JSON endpoint `round/<id>/progress/`.
- Management command `import_stats_csv`: imports a monthly statistics CSV (kills, pilots, FAT, Discord/Mumble) as the scores of a round, for testing with real numbers. Corps that are missing in the file get zero; corps that left the alliance are skipped. Migration `0014` (table `ImportedStat`).
- New scoring criterion *Discord / Mumble linked*: players with a linked Discord or Mumble account in Alliance Auth. Own weight in the settings, default 0 (off). Migration `0013`.

### Changed

- Access: only the CEO group (and Co-CEOs) get `basic_access`; Mining Officers and Leadership get `mining_officer`. Directors are no longer allowed to apply by default: the setting *Directors may apply too* now defaults to off (migration `0012`). On an existing install the stored value stays as it is, so check it in the settings page.
- The permission text no longer says "CEO/Director".
- Re-run distribution resets the progress bar to 0 %.
- The guide (How it works) takes the current settings: the Discord/Mumble line is shown when that criterion has a weight, and an unlimited value (32767) is shown as ∞.

## [0.1.17] - 2026-11-12

### Changed

- Permissions: members get no access to Moon Distribution. `moondistribution.basic_access` is meant for the CEO and director group only (not the member state); Mining Officers and Leadership get `mining_officer`. README updated accordingly, including the SIG leader note.

## [0.1.16] - 2026-11-12

### Changed

- Corptools is an optional extra (`pip install "aa-moondistribution[corptools]"`), no longer a hard dependency
- README: setup notes for the Corptools dependency chain, trust and permission notes, zKillboard outage behaviour, data protection
- Retention: the last finished round is kept until the next distribution is finished; then all older finished rounds are deleted (with their applications, allocations and scores)

## [0.1.15] - 2026-11-12

### Added

- **Value of one FAT per fleet type:** with aFAT every FAT now counts with a factor that depends on the fleet type of its FAT link (e.g. a *Mining* FAT = 0.5, a strategic op = 2). The factors are set on the settings page (type name exactly as in aFAT, case is ignored); fleet types without a factor – and all FATs of the AA built-in fleet activity tracking, which has no fleet types – use the new **default value of one FAT** (default 1, so nothing changes until a factor is set). The fleet value of a corp is the weighted sum and may have decimals.
- **New criterion "Intel / reports":** points for wormhole reports, intel and similar work. Report types with their points per report (e.g. *Wormhole report* = 2, *Intel* = 0.5) are managed in the settings; the Mining Officers enter the number of reports per corp and round on the round page (one entry per corp and type, replaced when entered again, locked once the round is distributed). Own weight in the settings (default 0 = off, so existing rounds are not affected); the value is scaled against the best corp like every other criterion and divided by the active members in per-member mode.
- Ranking on the round page shows the intel column (when the criterion was on) and the weighted fleet value; the settings snapshot of a distributed round keeps the weights, the fleet factors and the report points
- Guide: fleet values per type, the intel criterion and the points per report are shown with the current settings in all 12 languages
- Admin: fleet type factors, report types and report entries
- Migration `0011_scoring_fleet_factors_intel`

### Changed

- `CorporationScore.fleet_participations` is now a decimal number (weighted FATs)

## [0.1.14] - 2026-10-30

### Changed

- Moon tables less squeezed: long corp names (owner, last assigned) are cut with "…" and shown in full as tooltip, the round of the last assignment is a small second line, the source is a short label (Sheet / Corptools)

## [0.1.13] - 2026-10-30

### Added

- **SIGs reserve moons per round:** new tab "SIGs". A SIG is an AA group (e.g. G-4); its group leaders tick the moons the SIG needs for a round (draft or open), a Mining Officer approves or rejects each claim (or all at once, with a note). Approved moons are taken out of the distribution, are no longer offered on the application page and in the Excel template, and are listed as "Reserved for SIGs" on the round page. Officers get a notification for new claims, the SIG leader for the decision. Officers manage which AA groups are SIGs.
- **Monthly rental per moon:** the owner sheet with the rental column (`System | Planet | Mond | Qualität | Corp | Tax Rate 20 %`) is recognised by the moon import; amounts like `1.095.000.000,00` are stored per moon and always updated to the current value. Shown as "Rental / month" (e.g. 180M, 1.1B) on the round page, the application page, the SIG page, the moon list, the moon form and in the Excel template.
- Guide: SIG reservations and rental explained in all 12 languages
- Migration `0010_sigs_rental`

### Changed

- Excel template: new column "Rental / month"; the import finds the ID column by its header, so templates exported with v0.1.12 can still be imported

### Fixed

- Round page crashed (`VariableDoesNotExist`) for an application without user (e.g. user deleted)

## [0.1.12] - 2026-10-29

### Added

- **Excel template for corps without Auth access** (e.g. players behind the Chinese firewall, where the EVE SSO fails): officers download a template of the round with all moons of the pool and their details (region, rarity, best %, composition, current owner), bilingual English/Chinese. The CEO enters the corp ticker and an x next to the wanted moons and sends the file back; the officer imports one or several returned files on the round page. Same rules as a normal application (alliance corp, pool moons only, no R64, max. wishes, probation); every file is reported as imported or with the reason why not. No public page – everything stays behind the login.
- Corps **without any player in the Auth** whose application was entered by an officer (Excel template or "apply for corp") are rated by **PvP and fleets only** – active members and activity rate are left out instead of counting as 0, the weights are re-scaled. Marked on the round page and in the ranking.
- Fleets: with aFAT, fleet members who are not registered in the Auth now count for the corp they are in
- *Corps* page: number of players registered in the Auth per corp and a hint for corps without Auth access
- Guide: Excel template explained in all 12 languages
- Migration `0009_excel_template`

### Changed

- New dependency `openpyxl` (Excel files)

## [0.1.11] - 2026-10-29

### Added

- **Probation for new corps:** corps can only apply after they have been in the alliance for a number of months set in the settings (default 3, 0 = off), counted from their last join. The join date comes from the public EVE alliance history (ESI, no token) and is refreshed when a round is opened, on an officer button and right before a round is distributed; requests never call ESI.
- Applications of corps still in their probation are blocked (with the end date of the probation) and dropped at distribution time; the applicant gets a notification, the round page lists the corps that were not considered
- New officer page **Corps**: alliance corps with EVE member count, join date, end of probation and status; officers can make an **exception** per corp with a reason
- If ESI is not reachable a corp is never blocked (status "unknown")
- Guide: probation explained in all 12 languages (only shown when it is switched on)
- Migration `0008_probation`

### Changed

- Requires `allianceauth>=5.2` and `django-esi>=9.4` (OpenAPI ESI client, part of every AA ≥ 5.2 install)

## [0.1.10] - 2026-10-29

### Added

- **Activity rate** as a new scoring criterion: share of all characters in the corp (EVE member count) that logged in within the active days (Corptools login data) – corps where almost everybody is really active score well regardless of their size; characters not registered in the Auth count as inactive. Own weight in the settings (default 15), not divided in per-member mode.
- Member numbers per applying corp on the round page, live during the application week: members in EVE, players in the Auth, active players, activity rate
- Ranking shows the activity rate (active characters / EVE members) next to active / registered players
- "How it works" guide explains the activity rate in all 12 languages

### Changed

- New default weights: PvP 40, Fleets 35, active members 10, activity rate 15 – migration `0007_activity_rate` switches a settings row that still has the old defaults (50/40/10); custom weights stay and get the activity rate weight 15 (set it to 0 to ignore it)

## [0.1.9] - 2026-10-29

### Added

- **"How it works" guide** for the corps in all 12 Alliance Auth languages (EN, DE, ES, FR, IT, NL, PL, RU, UK, JA, KO, ZH) – explains timeline, application, scoring, bonuses and allocation and always shows the current settings; language follows the user's AA language, switch on the page (e.g. to copy a version to Discord)
- Officer shortcut "apply for corp" also on the round page

### Changed

- **No more priorities:** corps simply tick the moons they want (live counter, limit from the settings). All ticked moons count the same; on its turn a corp gets the best of its moons that is still free (rarity first, then share of the valuable ore). Migration `0006_wishes_without_ranking` removes the unique-priority constraint.
- Applications on the round page show the wanted moons with their rarity; the "Wish #" column is gone

### Fixed

- "Apply for corp" with an empty corp list (no alliance ID set) ended in a 404 – now a hint with a link to the settings

## [0.1.8] - 2026-10-29

### Added

- **Current owner from the owner sheet** (`System | Planet | Moon | Type | Corp`): the corp is linked to the AA corp, unknown corps are kept as text (`Moon.owner_name`, migration `0005_moon_owner_name`); owner editable per moon
- **German translation** of the whole UI
- System check `moondistribution.W002` when no fleet tracker is installed (and `W001` without Corptools)
- GitHub Actions workflow running the tests against Alliance Auth 5.2 and 5.4

### Changed

- Compact moon tables: composition as small chips in its own column (not affected by theme badge styles), empty owner column hidden, best moons (rarity + best share) on top by default
- Moon import from sheets/scans and the Corptools import run as background tasks – the officer gets an AA notification with the result
- Mining Officers no longer need `basic_access` in addition (menu entry and pages)
- Menu badge (open rounds) is cached instead of one query per page load
- Dates shown in EVE format `YYYY-MM-DD HH:MM`
- Distribution results (scores, allocations) are read-only in the Django admin
- Settings use `django-solo`, logging uses AA's extension logger
- Director role only counts from active Corptools characters
- `allianceauth>=5.0,<6`, `allianceauth-corptools>=3.4`; tests are no longer shipped in the package
- README: Docker installation, upgrade, uninstall, data protection notes

### Fixed

- Error page when the Celery broker is unreachable – now a message, the round stays closed for a later re-run
- Two people saving the same corp's application at the same moment could cause an error

## [0.1.7] - 2026-10-29

### Added

- **Sortable moon tables** on the round page, the application page and the moon list – click a column header to sort, **Shift+click** to add further sort levels (shown as 1, 2, … in the header)
- Rarity column sorts by class first and then by the share of the valuable ore (e.g. all R32 with the best % on top, then R16 …)
- New column **"Best %"**: share of the best ore of the moon's own class (falls back to the rarest ore or the % note of the simple sheet)

## [0.1.6] - 2026-10-29

### Changed

- **Mining removed from the scoring** – corps are now rated by PvP (zKillboard), fleet activity (aFAT / AA FAT) and active members only
- New default weights: PvP 50, Fleets 40, active members 10 (an existing settings row that still has the old defaults is switched automatically, custom weights stay)
- Migration `0004_remove_mining` (removes the mining weight and the mining columns of the scores)

## [0.1.5] - 2026-10-29

### Fixed

- `TooManyFieldsSent` when creating a round with 1000+ moons: the moon selection of the round form, the wishlist on the application page and the bulk selection on the moon list are now sent as one field each, so pools of any size stay below Django's `DATA_UPLOAD_MAX_NUMBER_FIELDS`

### Changed

- R64 moons are not offered in the round form and a posted R64 is rejected (covered by tests)

## [0.1.4] - 2026-10-29

### Added

- **Region tabs**: moons are grouped by region (e.g. Esoteria / Feythabolis) on the application page, the round page, the round form and the moon list
- Region is filled automatically from the EVE map data (eve_sde from Corptools, eveuniverse as fallback) on every import and by the daily task; editable per moon for systems that are not in the map data
- Migration `0003_moon_region`

## [0.1.3] - 2026-10-29

### Added

- Sheet import: rows copied from Google Sheets/Excel are recognised directly – any layout with `system | planet | moon` plus category and/or ores with their share (alliance sheet, Fey sheet, ESO sheet); the planet number becomes the EVE roman numeral ("02V-BK VI - Moon 15")
- **Moon composition**: ores and their share are stored per moon (from sheets and in-game scans) and shown on the moons page, the round page and when applying; without a category column the rarity is taken from the best ore
- Rarity colours like in the alliance sheets: R64 red, R32 orange, R16 green, R8 blue, R4 white
- Migration `0002_moon_composition`
- Round page (officers): number of applications per moon, live during the application week, most wanted moons first
- Moon note shown next to the owner on the round page

## [0.1.2] - 2026-10-29

### Added

- Moon scans / moon list can now also **create** missing moons (name, system and rarity) – for alliances whose corps have no corp token in Corptools, so the refineries are not visible there

## [0.1.1] - 2026-10-29

### Added

- Rarity from moon scans: paste any number of in-game moon scan results (or a simple "moon; R32" list) – the rarity is taken from the best ore, variants like "Glistening Zircon" included
- Rarity from aa-moonmining: if installed, missing rarities are filled automatically on every moon import, or all at once with one button
- Moons page: filter by rarity / "no rarity" with counter, search by moon or system, bulk edit (set rarity, activate/deactivate) for ticked moons

## [0.1.0] - 2026-10-29

### Added

- Rounds with activity period and moon pool; opening a round starts a one-week application phase (configurable)
- Moon import from Corptools refineries (Athanor/Tatara) + manual moons with rarity and notes
- Applications with prioritised wishlist by CEO/directors, officers can apply for any corp
- Scoring by mining (Corptools), PvP (zKillboard), active members and fleets (aFAT / AA FAT), configurable weights, optional per-member mode
- Automatic draft-style allocation exactly once when the application phase ends, max. moons per corp
- Distribution protected against double runs (QueueOnce + atomic status switch), no automatic retry
- Fairness: R64 exclusion, R32/R16 limit per corp, automatic compensation bonus from the previous round, manual bonus/malus per corp with visible reason
- Results page, AA notifications for applicants, re-run distribution
- Celery tasks `sync_moons` (daily) and `process_rounds` (every 10 minutes)
