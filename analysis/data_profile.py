"""Stage 1, Section 5: quality, gaps and private data in each dataset file.

Usage: python3 data_profile.py path/to/05_Datasets
"""
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict

PII = {
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "phone": re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{8,}\d)(?!\w)"),
    "ipv4": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    "api_key_like": re.compile(r"\b(?:sk|pk|key|tok|api)[_-][A-Za-z0-9_-]{8,}\b", re.I),
    "long_token": re.compile(r"\b[A-Za-z0-9]{32,}\b"),
    "card_like": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    "url": re.compile(r"https?://\S+"),
    "cust_or_acct_id": re.compile(r"\b(?:CUST|ACCT|ACC|ORG)-?\d{3,}\b", re.I),
}


def load(folder, name):
    return json.load(open(os.path.join(folder, name), encoding="utf-8"))


def pii_scan(texts, label):
    hits = defaultdict(list)
    for tid, text in texts:
        for kind, rx in PII.items():
            for m in rx.findall(text or ""):
                hits[kind].append((tid, m))
    print(f"  Private-data patterns in {label}:")
    if not hits:
        print("    none found")
    for kind, lst in sorted(hits.items()):
        ex = ", ".join(f"{t}:{m!r}" for t, m in lst[:3])
        print(f"    {kind:<16} {len(lst):>3} hits in {len({t for t, _ in lst})} records   e.g. {ex}")


def text_quirks(texts, label):
    non_ascii = sum(any(ord(c) > 127 for c in t) for _, t in texts)
    ctrl = sum(any(unicodedata.category(c) == "Cc" and c not in "\n\t\r" for c in t) for _, t in texts)
    lens = sorted(len(t) for _, t in texts)
    print(f"  {label}: non-ASCII {non_ascii}, control chars {ctrl}, "
          f"length min/median/max {lens[0]}/{lens[len(lens) // 2]}/{lens[-1]}")


def tickets(folder, name):
    d = load(folder, name)
    print(f"\n== {name}: {len(d)} tickets")
    ids = [t["ticket_id"] for t in d]
    print(f"  duplicate ticket_ids: {len(ids) - len(set(ids))}")
    bodies = Counter(t["body"].strip().lower() for t in d)
    dup = sum(c for c in bodies.values() if c > 1)
    print(f"  tickets whose body exactly duplicates another: {dup}")
    print(f"  empty subject: {sum(not t['subject'].strip() for t in d)} "
          f"(by channel: {dict(Counter(t['channel'] for t in d if not t['subject'].strip()))})")
    text_quirks([(t["ticket_id"], t["body"]) for t in d], "bodies")
    pii_scan([(t["ticket_id"], t["subject"] + " " + t["body"]) for t in d], "subject+body")
    names = Counter(t["customer_name"] for t in d)
    cust = defaultdict(set)
    for t in d:
        cust[t["customer_id"]].add((t["customer_name"], t["customer_tier"], t["customer_region"]))
    print(f"  distinct customer_ids {len(cust)}, distinct names {len(names)}; "
          f"ids with inconsistent name/tier/region: {sum(len(v) > 1 for v in cust.values())}")
    named_in_body = sum(t["customer_name"].split()[0].lower() in t["body"].lower() for t in d)
    print(f"  customer's first name appears in body: {named_in_body}")
    return d


def main(folder):
    dev = tickets(folder, "development_tickets.json")
    val = tickets(folder, "validation_tickets.json")
    overlap = {t["body"].strip().lower() for t in dev} & {t["body"].strip().lower() for t in val}
    print(f"\n  dev/validation exact body overlap: {len(overlap)}")
    print(f"  dev/validation shared customer_ids: "
          f"{len({t['customer_id'] for t in dev} & {t['customer_id'] for t in val})}")

    docs = load(folder, "documentation.json")
    print(f"\n== documentation.json: {len(docs)} articles")
    print("  by category:", dict(Counter(x["category"] for x in docs)))
    ages = sorted(x["last_reviewed_days_ago"] for x in docs)
    print(f"  last_reviewed_days_ago min/median/max: {ages[0]}/{ages[len(ages) // 2]}/{ages[-1]}")
    for x in sorted(docs, key=lambda x: -x["last_reviewed_days_ago"])[:6]:
        print(f"    {x['last_reviewed_days_ago']:>4} days  {x['doc_id']:<16} {x['title']}")
    lens = sorted(len(x["content"]) for x in docs)
    print(f"  content length min/median/max chars: {lens[0]}/{lens[len(lens) // 2]}/{lens[-1]}")
    doc_ids = {x["doc_id"] for x in docs}
    broken = [(x["doc_id"], r) for x in docs for r in x["related_docs"] if r not in doc_ids]
    print(f"  related_docs pointing at missing articles: {broken or 'none'}")
    pii_scan([(x["doc_id"], x["content"]) for x in docs], "article content")

    cited = Counter(i for t in dev + val for i in t["labels"]["expected_doc_ids"])
    print(f"  articles never cited by any dev/val ticket: {sorted(doc_ids - set(cited)) or 'none'}")
    print(f"  cited ids that don't exist in corpus: {sorted(set(cited) - doc_ids) or 'none'}")
    by_intent = defaultdict(Counter)
    for t in dev:
        for i in t["labels"]["expected_doc_ids"]:
            by_intent[t["labels"]["intent"]][i] += 1
    all_intents = sorted({t["labels"]["intent"] for t in dev})
    print("  intents with no article ever cited:", [i for i in all_intents if not by_intent[i]])
    stale_cited = [(x["doc_id"], x["last_reviewed_days_ago"], cited[x["doc_id"]])
                   for x in docs if x["last_reviewed_days_ago"] > 180]
    print(f"  articles reviewed >180 days ago (id, age, times cited): {stale_cited or 'none'}")

    gt = load(folder, "ground_truth_responses.json")
    print(f"\n== ground_truth_responses.json: {len(gt)} responses")
    print("  keys:", list(gt[0].keys()))
    print("  written_by:", dict(Counter(g.get("written_by") for g in gt)))
    dev_ids = {t["ticket_id"] for t in dev}
    val_ids = {t["ticket_id"] for t in val}
    gids = [g["ticket_id"] for g in gt]
    print(f"  ticket_ids in dev: {sum(i in dev_ids for i in gids)}, in validation: "
          f"{sum(i in val_ids for i in gids)}, in neither: {sum(i not in dev_ids | val_ids for i in gids)}")
    print("  intents covered:", len({g['intent'] for g in gt}), "of", len(all_intents))
    missing = sorted(set(all_intents) - {g["intent"] for g in gt})
    print("  intents with no reference answer:", missing or "none")
    bad_cite = [(g["ticket_id"], i) for g in gt for i in g["expected_doc_ids"] if i not in doc_ids]
    print(f"  reference answers citing missing articles: {bad_cite or 'none'}")
    nc = Counter(c for g in gt for c in g.get("must_not_claim", []))
    print("  most common must_not_claim:", nc.most_common(6))
    pii_scan([(g["ticket_id"], g["reference_response"]) for g in gt], "reference responses")


if __name__ == "__main__":
    main(sys.argv[1])
