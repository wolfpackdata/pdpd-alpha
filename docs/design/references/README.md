# Design references

Material Ry supplies as design direction: existing web applications worth stealing from, and
screenshots or images of specific interactions.

| Folder | Holds |
|---|---|
| [`apps/`](apps/) | Existing web apps used as reference, each with a note on *what specifically* to take from it |
| [`screenshots/`](screenshots/) | Images — screenshots, mockups, sketches |
| [`sketches/`](sketches/) | Interactive HTML sketches of pdpd screens, self-contained — open in a browser |

## How to use these

A reference is only useful with a stated reason. "This app is nice" tells the design spec
nothing; "this app's diff view makes a 200-line change reviewable in five seconds, and our
review-before-apply screen has the same job" tells it everything.

So every reference gets: **what it is**, **what to take**, and **what to leave** — and, where
the reference has one, **how it handles mobile** (pdpd's own mobile surface is a dedicated
viewer-and-revert view, [ADR 0005](../../decisions/0005-mobile-support.md), so mobile patterns
worth stealing are in scope for the app references).

## Screenshot naming

`<app-or-topic>-<what-it-shows>.png` — e.g. `linear-command-palette.png`,
`shopify-bulk-editor.png`. Committed to the repo in plain git (no LFS unless this grows into
hundreds of megabytes).
