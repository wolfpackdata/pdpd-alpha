<!--
  Round-report template. Copy this file to `vX.Y.Z-report.md` (e.g. `v3.0.1-report.md`)
  for each multi-agent fix/update round, and fill it in. A repo's CLAUDE.md may place
  reports elsewhere (e.g. SetMaster 3 uses `build-notes/vX.Y.Z-fix-report.md`); per the
  precedence rule that location wins.

  Reports are the DEEP record. They LINK the CHANGELOG version section, never duplicate it.
  See docs/sop/04-versioning-and-changelog.md and docs/sop/runbooks/fix-round.md.
-->

# vX.Y.Z — Round Report

| | |
|---|---|
| **Version** | `vX.Y.Z` |
| **Date** | `YYYY-MM-DD` |
| **Tag** | `vX.Y.Z` on the `develop` bump-merge commit `<sha>` |
| **Changelog** | [`vX.Y.Z` section](../../CHANGELOG.md) |

## Summary

One short paragraph: what this round delivered and why these issues were batched together.

## Issues addressed

| Issue | Title | Label(s) | PR | Verification |
|---|---|---|---|---|
| #N | … | `bug` | #PR | ✅ passed / ⏳ awaiting Ry |

> Every issue here carries `fixed-on-develop` (or is closed). The version marks **what was
> delivered**, not what Ry has verified.

## PRs merged

| PR | Title | Addresses | Merged to `develop` |
|---|---|---|---|
| #PR | `fix(scope): …` | #N | `YYYY-MM-DD` |

## Verification results

Per PR, the local suites run before merge and their outcome (repos generally have no CI):

- **#PR** — `<commands run>` → result.

## Version bump

- **Strings updated (one PR):**
  - `<file>` → `vX.Y.Z`
  - root `CHANGELOG.md`
- **Tag:** `vX.Y.Z` on the `develop` merge commit.

## Notes / follow-ups

- Anything deferred, known-open, or worth flagging for the next round.
