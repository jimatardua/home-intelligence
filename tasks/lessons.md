# Lessons

Patterns from corrections, so the same mistake isn't repeated.

## 2026-12-02 — Try the cheap, reversible path before recommending a migration

**What happened:** Getting Home Assistant control of the Onforu spotlights, I
recommended re-pairing them from the Onforu app into Tuya's own app to get
their local keys. Onforu turned out to be a rebranded Tuya app with the same
User Code screen, so trying tuya-local's QR login with the Onforu account
first would have cost nothing. It might have avoided the re-pair, or at
least confirmed it was needed.

**Rule:** Before recommending anything that resets, re-pairs, migrates or
reconfigures a device or account, list the options that leave things as they
are, and try the cheapest one that's reversible first. Present the migration
only once that has failed, or explain why it can't work.

## 2026-12-02 — Check HACS availability and version limits before giving install steps

**What happened:** I gave HACS install steps for tuya-local without checking
that it's in HACS's default list (it isn't; it must be added as a custom
repository), or that its latest release supports domus's Home Assistant
version (it needs 2026.11; domus runs 2026.7.2). Jim hit "no repositories
matching" partway through.

**Rule:** Before walking Jim through installing an integration, check on
domus: is it in `.storage/hacs.repositories`, and what minimum Home Assistant
version does the target release's `hacs.json` require, compared with
`.HA_VERSION`?

## 2026-12-11 — Calibrate a meter against an independent source, not only its own dials

**What happened:** I read the gas meter's dials as if the dial labelled
"1,000,000 PER REV" were the millions digit. On these dials each digit is a
tenth of a revolution, so the four bottom dials read 100,000s down to 100s of
cubic feet. That made every dial reading 10× too high, and the collector's
calibration came out as 10 ft³ per count with a 1,000,000 ft³ offset. The
second-day photo "confirmed" it, because the same misreading inflated both
days equally, so the check was circular. The collector went live and
published 27,934.4 CCF (real: about 2,793) before Jim's Enbridge bill
exposed the error: it shows 137 CCF over 26 days, about 5.3 CCF/day, while
the bad calibration implied about 52 CCF/day. I caught it within minutes,
stopped the service and cleared the retained MQTT messages. HA had not yet
compiled any statistics.

**Rule:** Before trusting a meter calibration, cross-check the implied usage
rate against an independent number, such as a utility bill's billed volume
per day or its meter-read index. A check that only re-reads the same
instrument the same way cannot catch a reading-method error. On analogue
dials, "N PER REV" means each digit is N/10.

## 2026-12-11 — `pkill -f` over SSH can match its own command line

**What happened:** `ssh host 'pkill -f "gas_collector --dry-run"; ...'`
matched the remote `bash -c` running that very string, killed it, and the
SSH session exited 255 with the target only half stopped.

**Rule:** Over SSH, kill by PID (`pgrep` first, then `kill <pid>`), or use a
pattern that can't match itself, such as `pkill -f "[g]as_collector"`.
