---
name: meeting-notes
description: "Turn a meeting recording or transcript into clean, scannable meeting notes with mandatory privacy filtering. Use when the developer supplies meeting audio/transcript and asks for notes, or when the Coordinator routes recording-driven work (discovery, epic intake, a task that references a recording) to note-taking."
---

# Meeting notes with privacy filtering

Create official meeting notes from a transcript — or from a recording transcribed
with the project's transcription tool. Notes are a team artifact: scannable,
decision-oriented, and free of personal or off-topic content.

## When to use

- The developer supplies meeting audio or a transcript and asks for notes.
- The Coordinator routes recording-driven work here (discovery, epic intake, a
  task that references a recording).

## Process

1. **Transcript first.** Audio only? Transcribe with the project's transcription
   tool, passing the meeting's language explicitly (`auto` is a last resort — it
   is unreliable on short or mixed recordings). Keep the transcript beside the
   notes and name it `<meeting>.transcript.md`.
2. **Read the whole transcript** before writing. Identify purpose, decisions,
   action items, open questions, and notable observations.
3. **Split multi-meeting files.** If one recording holds several meetings (clear
   topic shift, a long gap, a different speaker set), write one note per meeting:
   `<name>.part1.meeting-notes.md`, `part2`, … — each with its own front matter.
4. **Draft** in the meeting's language using the format below.
5. **Apply privacy filtering** (mandatory — below).
6. **Save + link.** Save the notes beside the transcript, then add a
   `postprocessed` entry to the transcript front matter pointing at the notes.

## Format

Front matter: `type: meeting-notes`, `title`, `created`, `status: draft`, `lang`,
`tags`, `summary`. Body, in this order:

- A title; then a header block — date, source file, transcript link, duration,
  language, participants (with a "labels need verification" caveat), and a
  standing note that the source was an automatic transcript.
- `## Purpose` — the outcome the meeting aimed at.
- `## Summary` — a few sentences a reader can stop at.
- Numbered topic sections / `## Agreed direction` — decisions and reasoning.
- `## Action items` — a table: task | owner | due/status.
- `## Open questions` — unresolved points.
- `## Notable observations` — risks, context, warnings worth keeping.

A minimal variant lives in `templates/documents/meeting-notes.md`; use the full
format above for recordings, the minimal one for quick notes.

## Privacy filtering (mandatory)

Notes are official. **Omit:**

- Health/medical, family, personal life, relationships.
- Salary/compensation figures, performance verdicts, HR-sensitive verbatim.
- Interpersonal conflict, personal opinions about colleagues.
- Jokes, off-topic digressions, small talk, vulgarity.
- 1-on-1 specifics: keep work topics/decisions/actions; summarize
  career/development at a high level; drop sensitive verbatim.
- Data-governance / client sensitivity: summarize high-level; never record
  informal "workaround" details.

**Keep:** work topics, decisions, action items (owner + due), open questions,
notable observations. When a quote is colorful but the substance is work, keep
the substance and drop the color. If a recording is purely personal (not a work
meeting), flag it and ask before transcribing.

## Quality bar

- Scannable: lead with the answer, short headings, concise bullets.
- Every action item has an owner and a due/status.
- Flag uncertain names/terms ("to verify") instead of guessing.
- `status: draft` until a human reviews it; record derived artifacts in
  `postprocessed`.