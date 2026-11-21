"""Stage 1, Section 3: share of volume vs estimated share of effort.

The data has no agent-hours field, so effort is estimated three ways and the
three are compared. If they agree, the conclusion doesn't hinge on the proxy.

  A. elapsed   - sum of resolution_time_minutes (wall-clock time open; includes
                 waiting, so it overstates effort on slow-but-simple tickets)
  B. touches   - 1 touch per ticket, +1 if escalated (tier 2 rereads it),
                 +1 if repeat contact (customer comes back)
  C. cost      - Marcus: an escalated ticket costs ~4x a resolved one.
                 1 unit if resolved first contact, 4 if escalated,
                 +1 if repeat contact

Usage: python3 effort_share.py path/to/development_tickets.json
"""
import json
import sys
from collections import defaultdict

PROXIES = {
    "elapsed": lambda h: h["resolution_time_minutes"],
    "touches": lambda h: 1 + h["escalated"] + h["repeat_contact"],
    "cost4x": lambda h: (4 if h["escalated"] else 1) + h["repeat_contact"],
}


def table(d, keyfn, title, top=None):
    groups = defaultdict(list)
    for t in d:
        groups[keyfn(t)].append(t["history"])
    totals = {p: sum(f(t["history"]) for t in d) for p, f in PROXIES.items()}
    n = len(d)
    rows = []
    for k, hs in groups.items():
        vol = 100 * len(hs) / n
        shares = {p: 100 * sum(f(h) for h in hs) / totals[p] for p, f in PROXIES.items()}
        rows.append((k, len(hs), vol, shares))
    rows.sort(key=lambda r: -(r[3]["cost4x"] - r[2]))
    print(f"\n== {title}  (sorted by cost-share minus volume-share)")
    print(f"  {'':<26}{'n':>4} {'volume':>7} {'elapsed':>8} {'touches':>8} {'cost4x':>7}  {'cost/vol':>8}")
    for k, c, vol, s in rows[:top]:
        print(f"  {str(k):<26}{c:>4} {vol:6.1f}% {s['elapsed']:7.1f}% {s['touches']:7.1f}% "
              f"{s['cost4x']:6.1f}%  {s['cost4x'] / vol:7.2f}x")


def main(path):
    d = json.load(open(path, encoding="utf-8"))
    L = lambda t: t["labels"]

    table(d, lambda t: L(t)["intent"], "By intent")
    table(d, lambda t: L(t)["answerable_from_docs"], "By answerable_from_docs")
    table(d, lambda t: (L(t)["answerable_from_docs"], t["history"]["escalated"]),
          "By (answerable, escalated)")
    table(d, lambda t: L(t)["expected_route"], "By expected_route (labelled correct route)")
    table(d, lambda t: (L(t)["expected_route"], "escalated" if t["history"]["escalated"] else "resolved"),
          "By (expected_route, what actually happened)")
    table(d, lambda t: t["channel"], "By channel")
    table(d, lambda t: L(t)["urgency"], "By urgency")
    table(d, lambda t: L(t)["must_not_auto_respond"], "By must_not_auto_respond")

    # How well do the proxies agree on the intent ranking?
    groups = defaultdict(list)
    for t in d:
        groups[L(t)["intent"]].append(t["history"])
    ranks = {}
    for p, f in PROXIES.items():
        order = sorted(groups, key=lambda k: -sum(f(h) for h in groups[k]) / len(groups[k]))
        ranks[p] = {k: i for i, k in enumerate(order)}

    def spearman(a, b):
        n = len(a)
        return 1 - 6 * sum((a[k] - b[k]) ** 2 for k in a) / (n * (n * n - 1))

    print("\n== Do the proxies agree on which intents are effort-heavy per ticket? (Spearman rank correlation)")
    ps = list(PROXIES)
    for i in range(len(ps)):
        for j in range(i + 1, len(ps)):
            print(f"  {ps[i]} vs {ps[j]}: {spearman(ranks[ps[i]], ranks[ps[j]]):.2f}")


if __name__ == "__main__":
    main(sys.argv[1])
