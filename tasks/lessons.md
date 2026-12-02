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
