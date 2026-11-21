"""Fluent vs non-fluent outcomes, broken down so other factors don't hide a gap.

Usage: python3 fluency_cut.py path/to/development_tickets.json
"""
import json
import random
import sys
from collections import defaultdict
from statistics import mean, median

METRICS = {
    "FCR%": lambda h: 100 * mean(x["first_contact_resolution"] for x in h),
    "repeat%": lambda h: 100 * mean(x["repeat_contact"] for x in h),
    "CSAT": lambda h: mean(x["csat_rating"] for x in h),
    "med_min": lambda h: median(x["resolution_time_minutes"] for x in h),
}


def stats(rows):
    h = [t["history"] for t in rows]
    return {k: f(h) for k, f in METRICS.items()} if h else None


def fmt(s, n):
    if not s:
        return f"{'n=0':>6}" + " " * 34
    return (f"{'n=' + str(n):>6} {s['FCR%']:5.0f}% {s['repeat%']:5.0f}% "
            f"{s['CSAT']:5.2f} {s['med_min']:7.0f}")


def compare(d, keyfn, title, min_n=8):
    print(f"\n== {title}   (columns: n  FCR  repeat  CSAT  median-min; fluent | non-fluent | CSAT gap)")
    groups = defaultdict(lambda: {"fluent": [], "non_fluent": []})
    for t in d:
        groups[keyfn(t)][t["language_fluency"]].append(t)
    for k in sorted(groups, key=lambda k: -sum(map(len, groups[k].values()))):
        f, nf = groups[k]["fluent"], groups[k]["non_fluent"]
        sf, snf = stats(f), stats(nf)
        gap = f"{snf['CSAT'] - sf['CSAT']:+.2f}" if sf and snf else "  -"
        flag = "  (small n)" if min(len(f), len(nf)) < min_n else ""
        print(f"  {str(k):<24}{fmt(sf, len(f))} | {fmt(snf, len(nf))} | {gap}{flag}")


def standardised(d, keyfn, label):
    """Non-fluent outcomes reweighted to the fluent group's mix of `keyfn`.

    Answers: if non-fluent customers had the same mix of (e.g.) intents as fluent
    ones, what would their CSAT/FCR be?
    """
    f = [t for t in d if t["language_fluency"] == "fluent"]
    nf = [t for t in d if t["language_fluency"] == "non_fluent"]
    by_nf = defaultdict(list)
    for t in nf:
        by_nf[keyfn(t)].append(t["history"])
    wts = defaultdict(int)
    for t in f:
        wts[keyfn(t)] += 1
    usable = {k: w for k, w in wts.items() if by_nf[k]}
    W = sum(usable.values())
    csat = sum(w * mean(x["csat_rating"] for x in by_nf[k]) for k, w in usable.items()) / W
    fcr = sum(w * mean(x["first_contact_resolution"] for x in by_nf[k]) for k, w in usable.items()) / W
    raw_f = stats(f)
    print(f"  mix of {label:<22} non-fluent CSAT {csat:.2f} (fluent {raw_f['CSAT']:.2f})  "
          f"FCR {100 * fcr:.1f}% (fluent {raw_f['FCR%']:.1f}%)   [{W}/{len(f)} fluent weight used]")


def permutation_p(d, metric="csat_rating", iters=10000, seed=0):
    """Two-sided p-value for the fluent vs non-fluent difference in mean `metric`."""
    vals = [(t["language_fluency"] == "non_fluent", t["history"][metric]) for t in d]
    nf_n = sum(v[0] for v in vals)
    xs = [float(v[1]) for v in vals]
    obs = mean(x for f, x in zip([v[0] for v in vals], xs) if f) - mean(x for f, x in zip([v[0] for v in vals], xs) if not f)
    rng = random.Random(seed)
    hits = 0
    for _ in range(iters):
        rng.shuffle(xs)
        diff = mean(xs[:nf_n]) - mean(xs[nf_n:])
        hits += abs(diff) >= abs(obs)
    return obs, hits / iters


def main(path):
    d = json.load(open(path, encoding="utf-8"))
    L = lambda t: t["labels"]

    compare(d, lambda t: "ALL", "Overall")
    compare(d, lambda t: L(t)["answerable_from_docs"], "By answerable_from_docs")
    compare(d, lambda t: t["channel"], "By channel")
    compare(d, lambda t: t["customer_tier"], "By tier")
    compare(d, lambda t: L(t)["urgency"], "By urgency")
    compare(d, lambda t: t["customer_region"], "By region")
    compare(d, lambda t: L(t)["expected_route"], "By expected_route")
    compare(d, lambda t: L(t)["intent"], "By intent")

    print("\n== Is the group mix different?  (share of each group)")
    for name, fn in [("channel", lambda t: t["channel"]), ("tier", lambda t: t["customer_tier"]),
                     ("region", lambda t: t["customer_region"]), ("urgency", lambda t: L(t)["urgency"]),
                     ("answerable", lambda t: L(t)["answerable_from_docs"])]:
        for grp in ("fluent", "non_fluent"):
            rows = [t for t in d if t["language_fluency"] == grp]
            cnt = defaultdict(int)
            for t in rows:
                cnt[fn(t)] += 1
            share = "  ".join(f"{k}:{100 * v / len(rows):.0f}%" for k, v in sorted(cnt.items(), key=lambda kv: str(kv[0])))
            print(f"  {name:<11}{grp:<11} {share}")

    print("\n== Standardised comparison (non-fluent reweighted to fluent mix)")
    standardised(d, lambda t: L(t)["intent"], "intent")
    standardised(d, lambda t: t["channel"], "channel")
    standardised(d, lambda t: (L(t)["intent"], L(t)["answerable_from_docs"]), "intent x answerable")

    print("\n== Is the overall gap bigger than chance?  (permutation test, 10,000 shuffles)")
    for m in ("csat_rating", "first_contact_resolution", "repeat_contact", "resolution_time_minutes"):
        obs, p = permutation_p(d, m)
        print(f"  {m:<26} non-fluent minus fluent = {obs:+.3f}   p = {p:.3f}")

    print("\n== Five non-fluent tickets, for reading (first five by id)")
    for t in sorted((t for t in d if t["language_fluency"] == "non_fluent"), key=lambda t: t["ticket_id"])[:5]:
        print(f"  {t['ticket_id']} [{t['channel']}, {L(t)['intent']}, CSAT {t['history']['csat_rating']}] {t['body'][:110]}")


if __name__ == "__main__":
    main(sys.argv[1])
