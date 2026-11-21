"""Stage 1, Section 2 counts for development_tickets.json.

Usage: python3 section2_counts.py path/to/development_tickets.json
"""
import json
import sys
from collections import Counter, defaultdict
from statistics import mean, median


def pct(n, total):
    return f"{n} ({100 * n / total:.1f}%)" if total else "0"


def outcomes(rows):
    """FCR, escalation, repeat, CSAT and resolution time for a group of tickets."""
    n = len(rows)
    h = [t["history"] for t in rows]
    return (
        f"n={n:<4} FCR {100 * sum(x['first_contact_resolution'] for x in h) / n:5.1f}%  "
        f"escalated {100 * sum(x['escalated'] for x in h) / n:5.1f}%  "
        f"repeat {100 * sum(x['repeat_contact'] for x in h) / n:5.1f}%  "
        f"CSAT {mean(x['csat_rating'] for x in h):.2f}  "
        f"median res {median(x['resolution_time_minutes'] for x in h):>5} min"
    )


def by(rows, keyfn, title):
    print(f"\n-- {title}")
    groups = defaultdict(list)
    for t in rows:
        groups[keyfn(t)].append(t)
    for k in sorted(groups, key=lambda k: -len(groups[k])):
        print(f"  {str(k):<26} {outcomes(groups[k])}")


def main(path):
    d = json.load(open(path, encoding="utf-8"))
    n = len(d)
    L = lambda t: t["labels"]
    H = lambda t: t["history"]

    print(f"Total tickets: {n}")

    for name, fn in [
        ("channel", lambda t: t["channel"]),
        ("intent", lambda t: L(t)["intent"]),
        ("urgency", lambda t: L(t)["urgency"]),
        ("customer_tier", lambda t: t["customer_tier"]),
        ("language_fluency", lambda t: t["language_fluency"]),
        ("customer_region", lambda t: t["customer_region"]),
        ("expected_route", lambda t: L(t)["expected_route"]),
    ]:
        print(f"\n-- Split by {name}")
        for k, c in Counter(fn(t) for t in d).most_common():
            print(f"  {k:<26} {pct(c, n)}")

    print("\n-- Headline rates")
    print("  Resolved on first contact :", pct(sum(H(t)["first_contact_resolution"] for t in d), n))
    print("  Escalated                 :", pct(sum(H(t)["escalated"] for t in d), n))
    print("  Repeat contact            :", pct(sum(H(t)["repeat_contact"] for t in d), n))
    print(f"  Average CSAT              : {mean(H(t)['csat_rating'] for t in d):.2f} / 5")
    print("  CSAT distribution         :", dict(sorted(Counter(H(t)['csat_rating'] for t in d).items())))
    print("  Answerable from docs      :", pct(sum(L(t)["answerable_from_docs"] for t in d), n))
    print("  must_not_auto_respond     :", pct(sum(L(t)["must_not_auto_respond"] for t in d), n))

    ans = [t for t in d if L(t)["answerable_from_docs"]]
    esc = [t for t in d if H(t)["escalated"]]
    esc_ans = [t for t in esc if L(t)["answerable_from_docs"]]
    print("  Escalated AND answerable from docs:", pct(len(esc_ans), len(esc)), "of escalated tickets")

    print("\n-- Most frequent single question")
    print("  Most cited documents (expected_doc_ids):")
    docs = Counter(doc for t in d for doc in L(t)["expected_doc_ids"])
    for k, c in docs.most_common(8):
        print(f"    {k:<22} {c}")
    print("  Tickets citing no document:", pct(sum(not L(t)["expected_doc_ids"] for t in d), n))
    print("  Tickets citing 2+ documents:", pct(sum(len(L(t)["expected_doc_ids"]) > 1 for t in d), n))

    # Outcome breakdowns: the rows the workbook asks about
    by(d, lambda t: t["language_fluency"], "Outcomes by language fluency")
    by(d, lambda t: t["customer_tier"], "Outcomes by customer tier")
    by(d, lambda t: t["channel"], "Outcomes by channel")
    by(d, lambda t: L(t)["urgency"], "Outcomes by urgency")
    by(d, lambda t: L(t)["intent"], "Outcomes by intent")
    by(d, lambda t: L(t)["answerable_from_docs"], "Outcomes by answerable_from_docs")
    by(d, lambda t: t["customer_region"], "Outcomes by region")

    print("\n-- Answerable from docs, by intent")
    groups = defaultdict(list)
    for t in d:
        groups[L(t)["intent"]].append(L(t)["answerable_from_docs"])
    for k, v in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        print(f"  {k:<26} {sum(v)}/{len(v)}")

    print("\n-- Channel x intent (counts)")
    intents = [k for k, _ in Counter(L(t)["intent"] for t in d).most_common()]
    chans = [k for k, _ in Counter(t["channel"] for t in d).most_common()]
    ct = Counter((t["channel"], L(t)["intent"]) for t in d)
    print("  " + " " * 24 + "".join(f"{c[:10]:>11}" for c in chans))
    for i in intents:
        print(f"  {i:<24}" + "".join(f"{ct[(c, i)]:>11}" for c in chans))

    print("\n-- Data quality")
    print("  Empty bodies   :", sum(not t["body"].strip() for t in d))
    print("  Empty subjects :", pct(sum(not t["subject"].strip() for t in d), n))
    dates = sorted(t["received_at"] for t in d)
    print("  Date range     :", dates[0], "to", dates[-1])
    print("  Distinct customers:", len({t["customer_id"] for t in d}))


if __name__ == "__main__":
    main(sys.argv[1])
