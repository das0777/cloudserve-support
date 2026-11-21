"""Split validation tickets into ones whose text appears in development ("seen")
and ones that don't ("novel"), so evaluation scores can be reported honestly.

Matching is on the ticket body after normalising case, whitespace and
punctuation, so trivial edits don't hide a repeat. The original validation file
is not modified: the full 80 still have to run for the gate (A9).

Usage:
  python3 split_validation.py DEV_JSON VAL_JSON OUT_DIR

Writes to OUT_DIR:
  validation_novel.json   tickets with no matching development body
  validation_seen.json    tickets whose body matches a development ticket
  split_manifest.json     counts, the matching rule, and which dev tickets each
                          seen ticket matched
"""
import json
import os
import re
import sys
from collections import Counter, defaultdict


def norm(text):
    text = (text or "").lower()
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def main(dev_path, val_path, out_dir):
    dev = json.load(open(dev_path, encoding="utf-8"))
    val = json.load(open(val_path, encoding="utf-8"))

    dev_by_body = defaultdict(list)
    for t in dev:
        dev_by_body[norm(t["body"])].append(t["ticket_id"])

    novel, seen, matches = [], [], {}
    for t in val:
        hit = dev_by_body.get(norm(t["body"]))
        if hit:
            seen.append(t)
            matches[t["ticket_id"]] = hit
        else:
            novel.append(t)

    assert len(novel) + len(seen) == len(val)
    assert not {t["ticket_id"] for t in novel} & {t["ticket_id"] for t in seen}

    def mix(rows, fn):
        return dict(Counter(fn(t) for t in rows).most_common())

    manifest = {
        "rule": "validation body matches a development body after lowercasing, "
                "replacing punctuation with spaces and collapsing whitespace",
        "source_files": {"development": os.path.basename(dev_path),
                         "validation": os.path.basename(val_path)},
        "counts": {"validation_total": len(val), "novel": len(novel), "seen": len(seen)},
        "composition": {
            name: {"novel": mix(novel, fn), "seen": mix(seen, fn)}
            for name, fn in {
                "intent": lambda t: t["labels"]["intent"],
                "channel": lambda t: t["channel"],
                "language_fluency": lambda t: t["language_fluency"],
                "customer_tier": lambda t: t["customer_tier"],
                "expected_route": lambda t: t["labels"]["expected_route"],
                "answerable_from_docs": lambda t: str(t["labels"]["answerable_from_docs"]),
            }.items()
        },
        "seen_matches": matches,
    }

    os.makedirs(out_dir, exist_ok=True)
    for name, data in [("validation_novel.json", novel), ("validation_seen.json", seen),
                       ("split_manifest.json", manifest)]:
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")

    print(f"validation {len(val)} -> novel {len(novel)}, seen {len(seen)}  (written to {out_dir})")
    for name in ("intent", "language_fluency", "expected_route", "answerable_from_docs"):
        print(f"  novel {name}: {manifest['composition'][name]['novel']}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
