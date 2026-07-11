# Pre-planning

Where Ry's spoken thinking becomes something the planning documents can be built on.

1. **`transcripts/`** — raw Loom transcript text, committed verbatim and never edited.
2. **`summaries/`** — Claude formats each transcript (or batch) into a categorized
   **pre-planning-summary-doc** using [`summaries/TEMPLATE.md`](summaries/TEMPLATE.md).
3. **Editing round** — Ry edits the summary and talks it through with Claude. The summary's
   "Open questions & contradictions" section is the agenda for that conversation.
4. **Settled** — once a summary's status reads `settled`, downstream docs may build on it.

**Nothing in `planning/`, `spec/`, or `design/` gets written from a transcript directly.**
The summary is the interface between the two, and it is the thing Ry has actually reviewed.
