"""Compare chunking / ranking options on labelled tickets (T-08, PRD open question on chunking).

    python -m evaluation.retrieval_study --input data/development_tickets.json \
        --output evaluation/results/retrieval_study

For each option it reports, on tickets whose labels name expected documents:
  hit@k  = share of tickets where an expected doc_id is among the top k distinct documents
and, for choosing the relevance floor, the top-1 score distribution on answerable vs
unanswerable tickets and how many of each a given floor would keep.

Options:
  section       — chunks are sections; top-k chunks as returned (several may share an article)
  section-doc   — chunks are sections; ranked per article by its best section (one per article)
  article       — chunks are whole articles

This script measures; it does not choose. The choice and the floor are recorded in
docs/decisions.md by the project owner.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from cloudserve.config import load_settings
from cloudserve.ingest import Ticket, ingest, load_raw
from cloudserve.retrieval import Retriever
from evaluation.metrics import percentile

KS = (1, 3, 5)
FLOORS = (0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50)


def ranked_docs(passages, per_doc: bool) -> list[str]:
    seen, out = set(), []
    for p in passages:
        if p.doc_id not in seen:
            seen.add(p.doc_id)
            out.append(p.doc_id)
    return out if per_doc else [p.doc_id for p in passages]


def study(rows, retriever: Retriever, per_doc: bool) -> dict:
    n_all = len(retriever.chunks)
    exp_rows = [r for r in rows if r["expected"]]
    hits = {k: 0 for k in KS}
    top1_ans, top1_unans = [], []
    misses = []
    for r in rows:
        ps = retriever.search(r["text"], n_all, per_doc=False)
        docs = ranked_docs(ps, per_doc)
        top = ps[0].score if ps else 0.0
        (top1_ans if r["answerable"] else top1_unans).append(top)
        if r["expected"]:
            for k in KS:
                hits[k] += bool(set(docs[:k]) & r["expected"])
            if not set(docs[:5]) & r["expected"]:
                misses.append({"ticket_id": r["ticket_id"], "expected": sorted(r["expected"]),
                               "got": docs[:3], "text": r["text"][:160]})
    n = len(exp_rows)
    return {
        "evaluated_on": n,
        **{f"hit@{k}": round(hits[k] / n, 4) for k in KS},
        "top1_score": {
            "answerable": {"n": len(top1_ans), "p10": percentile(top1_ans, 10),
                           "p50": percentile(top1_ans, 50), "p90": percentile(top1_ans, 90)},
            "unanswerable": {"n": len(top1_unans), "p10": percentile(top1_unans, 10),
                             "p50": percentile(top1_unans, 50), "p90": percentile(top1_unans, 90)},
        },
        "floor_keeps": {f"{f:.2f}": {
            "answerable": round(sum(s >= f for s in top1_ans) / max(1, len(top1_ans)), 4),
            "unanswerable": round(sum(s >= f for s in top1_unans) / max(1, len(top1_unans)), 4)}
            for f in FLOORS},
        "misses_at_5": misses,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evaluation.retrieval_study")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)

    raw = load_raw(Path(args.input))
    tickets = [t for t in ingest(raw) if isinstance(t, Ticket)]
    labels = {t.get("ticket_id"): t.get("labels") or {} for t in raw if isinstance(t, dict)}
    rows = [{"ticket_id": t.ticket_id, "text": t.text,
             "expected": set(labels.get(t.ticket_id, {}).get("expected_doc_ids") or []),
             "answerable": bool(labels.get(t.ticket_id, {}).get("answerable_from_docs"))}
            for t in tickets]

    settings = load_settings()
    results = {}
    for name, strategy, per_doc in (("section", "section", False),
                                    ("section-doc", "section", True),
                                    ("article", "article", True)):
        r = Retriever(settings, strategy=strategy, min_score=-1.0)
        r.build()
        results[name] = study(rows, r, per_doc)

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    (out / "retrieval_study.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"{'option':<12} {'n':>4} " + " ".join(f"hit@{k:<3}" for k in KS)
          + "   top1 p50 ans / unans")
    for name, s in results.items():
        t = s["top1_score"]
        print(f"{name:<12} {s['evaluated_on']:>4} "
              + " ".join(f"{s[f'hit@{k}']:.3f} " for k in KS)
              + f"   {t['answerable']['p50']:.3f} / {t['unanswerable']['p50']:.3f}")
    print(f"\nFull results (score floors, misses): {out / 'retrieval_study.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
