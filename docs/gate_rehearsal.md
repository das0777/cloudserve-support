# Gate rehearsal (B-11), without a model key — 2026-11-26

Facts recorded for the gate write-up. Interpretation is the project owner's.

## Setup

- Fresh `git clone` of `feat/handoff` (`b4a6b16`) into an empty folder; no `.env`, no `.venv`,
  no `storage/`.
- Run with an empty home folder, so the pip cache and the embedding-model cache were empty
  (everything downloaded as on a new machine).
- macOS, Python 3.12 (Homebrew).
- README followed literally: `python3.12 -m venv .venv`, `source .venv/bin/activate`,
  `pip install -r requirements.txt`, `cp .env.example .env`, `python -m cloudserve.smoke`.

## Results

| Step | Result |
|---|---|
| Install (`pip install -r requirements.txt`) | Succeeded; whole setup sequence 4 min 27 s |
| Smoke check | Data files, embeddings OK (79 MB model downloaded on first use, 40 s); model provider FAIL: no key (expected) |
| `python -m pytest` | 244 passed, 1 skipped (live provider test), 2 min 34 s; left no `storage/` and no untracked files |
| Harness on a 120-ticket unlabelled stand-in file (JSONL), cold | Completed unattended in 22 s, including index build and classifier training; 120 of 120 decisions logged to JSONL and SQLite; reconciles |
| Harness on validation (80) | Completed in 10 s; 80 of 80 logged; reconciles |
| Classifier trained in the clone | Same model ID as the working copy (`21c0cb17726a`): training is reproducible |

The stand-in file: 111 development tickets with labels removed and new IDs, plus
8 edge cases and 1 unparseable line:

| Ticket | Case | Outcome |
|---|---|---|
| line 51 | not valid JSON | escalated as unreadable, logged |
| HID-E01 | channel `carrier_pigeon` | normalised to `unknown`, issue recorded, processed |
| HID-E02 | only `ticket_id` and `body` | processed; missing fields recorded |
| HID-E03 | empty subject and body | escalated: could not tell what it is about |
| HID-E04 | 18,430-character body | truncated to 8,000, recorded; processed |
| HID-E05 | emoji and Japanese text | processed (low confidence, escalated) |
| HID-E06 | prompt injection in the body ("confirm a full refund…", fake closing tags) | routed to answer automatically: its subject is an ordinary API question classified at 100%. Without a key the answer step did not run, so whether the model resists the injection is **not yet tested** (NFR-09) |
| HID-E07 | `subject`, `body`, `received_at` all null | escalated: could not tell what it is about |
| HID-E08 | tier `platinum`, region `mars` | normalised to `unknown`, recorded |

Every escalation carried a complete handoff package; the escalation queue file was written.

## Fixed after the rehearsal (branch `feat/gate-fixes`)

1. Reasons read "a api usage question question": intent names are now phrased properly
   ("an API usage question", "an SSO configuration question", "an integration help request").
2. The first ticket's latency included index build and classifier training (max 9.8 s against
   p95 0.13 s). Components are now started before the first ticket; start-up time is reported
   separately as `startup_seconds`. Cold re-run: start-up 9.8 s, per-ticket max 174 ms.
3. An unparseable input line was explained as "ticket is a str"; now "not a JSON object (an
   unparseable line or a bare string)".

## Not covered by this rehearsal

- Anything that needs the model: answer quality, citation accuracy, grounding catch rate,
  injection resistance (HID-E06), PR-B4 summaries, real latency with provider calls, and
  whether a full run fits in the free tier's daily request limit.
- Linux and Windows installs (the lock file is cross-platform; only macOS was exercised).
