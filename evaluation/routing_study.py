"""Threshold sweep for routing on the development set (B-07, T-12).

    python -m evaluation.routing_study --output evaluation/results/routing_study

Runs the real `cloudserve.routing.route()` over every development ticket for each pair of
(CONFIDENCE_THRESHOLD, ROUTE_MIN_RETRIEVAL_SCORE). Intent probabilities are out-of-fold
from grouped 5-fold cross-validation (identical bodies in one fold), so each ticket is
judged by a model that never saw its text; in-sample confidences would all be near 1.0.

Per threshold pair:
  auto           tickets routed to answer automatically
  right_route    routed auto and labelled auto_respond
  right_doc      ... and the top retrieved article is one the label expects
  unsafe         routed auto but labelled escalate
  must_not       routed auto but labelled must_not_auto_respond (must be 0)
  routing_acc    share of tickets whose route matches the label
  unsafe_share   unsafe / auto

Also reports label consistency: how often identical ticket text carries different labels,
and the routing accuracy ceiling that implies for any router that reads only the text.
This script measures; choosing the thresholds and the criterion is the owner's decision.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

import numpy as np

from cloudserve.classify import (FALLBACK_INTENT, HEADS, N_ALTERNATIVES, Classification,
                                 embed, has_enough_text)
from cloudserve.config import DATA_DIR, load_settings
from cloudserve.ingest import Ticket, ingest, load_raw
from cloudserve.retrieval import Retriever
from cloudserve.routing import AUTO_RESPOND, route
from evaluation.classifier_study import grouped_cv_proba
from evaluation.harness import body_key

CONF_GRID = (0.30, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 0.99)
RET_GRID = (0.30, 0.40, 0.50, 0.55, 0.60, 0.65, 0.70)


def oof_classifications(texts, intents, groups, floor) -> list[Classification]:
    X = embed(texts)
    P, classes = grouped_cv_proba(X, np.array(intents), groups, "intent")
    out = []
    for text, row in zip(texts, P):
        ranked = sorted(((str(c), round(float(p), 4)) for c, p in zip(classes, row)),
                        key=lambda cp: (-cp[1], cp[0]))
        (top, conf), alts = ranked[0], ranked[1:1 + N_ALTERNATIVES]
        c = Classification(top, conf, [{"intent": i, "confidence": p} for i, p in alts],
                           predicted_intent=top)
        if not has_enough_text(text):
            c = Classification(FALLBACK_INTENT, 0.0, fallback=True,
                               fallback_reason="too little text to classify")
        elif conf < floor:
            c.intent, c.fallback, c.fallback_reason = FALLBACK_INTENT, True, "below floor"
        out.append(c)
    return out


def label_consistency(raw) -> dict:
    groups = defaultdict(list)
    for r in raw:
        groups[body_key(r.get("body"))].append(r.get("labels") or {})
    repeated = [v for v in groups.values() if len(v) > 1]
    conflicts = {f: sum(len({str(l.get(f)) for l in v}) > 1 for v in repeated)
                 for f in ("intent", "must_not_auto_respond", "answerable_from_docs",
                           "expected_route", "urgency")}
    ceiling = sum(Counter(l.get("expected_route") for l in v).most_common(1)[0][1]
                  for v in groups.values()) / len(raw)
    return {"distinct_bodies": len(groups), "repeated_bodies": len(repeated),
            "conflicting_labels_in_repeated_bodies": conflicts,
            "routing_accuracy_ceiling_text_only": round(ceiling, 4)}


def evaluate(rows, settings) -> dict:
    auto = right = right_doc = unsafe = must_not = agree = 0
    rules = Counter()
    for r in rows:
        d = route(r["cls"], r["passages"], settings, r["text"])
        rules[d.rule.split(":")[0]] += 1
        lab = r["labels"]
        is_auto, want_auto = d.action == AUTO_RESPOND, lab.get("expected_route") == AUTO_RESPOND
        agree += is_auto == want_auto
        if is_auto:
            auto += 1
            if want_auto:
                right += 1
                exp = set(lab.get("expected_doc_ids") or [])
                right_doc += (not exp) or r["passages"][0].doc_id in exp
            else:
                unsafe += 1
            must_not += bool(lab.get("must_not_auto_respond"))
    n = len(rows)
    return {"auto": auto, "right_route": right, "right_doc": right_doc, "unsafe": unsafe,
            "must_not": must_not, "routing_acc": round(agree / n, 4),
            "auto_share": round(auto / n, 4),
            "unsafe_share": round(unsafe / auto, 4) if auto else None,
            "rules": dict(rules)}


def render(result) -> str:
    lc, base = result["label_consistency"], result["settings"]
    L = ["# Routing threshold sweep (development set, out-of-fold intent scores)", "",
         f"{result['n']} tickets. Policy alternative threshold "
         f"{base['policy_alternative']:.2f}; relevance floor {base['relevance_floor']:.2f}.", "",
         "## Label consistency", "",
         f"{lc['repeated_bodies']} of {lc['distinct_bodies']} distinct bodies appear more than "
         "once. Repeated bodies with conflicting labels:", ""]
    L += [f"- `{f}`: {n} / {lc['repeated_bodies']}"
          for f, n in lc["conflicting_labels_in_repeated_bodies"].items()]
    L += ["", f"Routing accuracy ceiling for any router that reads only the text: "
              f"**{lc['routing_accuracy_ceiling_text_only']:.1%}**.", "",
          "## Sweep", "",
          "| Confidence ≥ | Retrieval ≥ | Auto | Right route | Right doc | Unsafe | Must-not | "
          "Routing acc. | Unsafe share |", "|---|---|---|---|---|---|---|---|---|"]
    for row in result["sweep"]:
        us = "n/a" if row["unsafe_share"] is None else f"{row['unsafe_share']:.1%}"
        L.append(f"| {row['confidence']:.2f} | {row['retrieval_score']:.2f} | {row['auto']} | "
                 f"{row['right_route']} | {row['right_doc']} | {row['unsafe']} | {row['must_not']} | "
                 f"{row['routing_acc']:.1%} | {us} |")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evaluation.routing_study")
    ap.add_argument("--input", default=str(DATA_DIR / "development_tickets.json"))
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)

    settings = load_settings()
    raw = [r for r in load_raw(Path(args.input)) if isinstance(r, dict)]
    pairs = [(r, t) for r, t in zip(raw, ingest(raw))
             if isinstance(t, Ticket) and all((r.get("labels") or {}).get(h) for h in HEADS)]
    keys = [body_key(r.get("body")) for r, _ in pairs]
    gid = {k: i for i, k in enumerate(dict.fromkeys(keys))}
    clss = oof_classifications([t.text for _, t in pairs],
                               [r["labels"]["intent"] for r, _ in pairs],
                               np.array([gid[k] for k in keys]), settings.intent_floor)
    retriever = Retriever(settings)
    retriever.build()
    rows = [{"cls": c, "passages": retriever.retrieve(t.text), "labels": r["labels"],
             "text": t.text}
            for (r, t), c in zip(pairs, clss)]

    sweep = []
    for tc in CONF_GRID:
        for tr in RET_GRID:
            s = replace(settings, confidence_threshold=tc, route_min_retrieval_score=tr)
            sweep.append({"confidence": tc, "retrieval_score": tr, **evaluate(rows, s)})
    result = {"n": len(rows),
              "settings": {"policy_alternative": settings.policy_alt_threshold,
                           "relevance_floor": settings.retrieval_min_score},
              "label_consistency": label_consistency([r for r, _ in pairs]),
              "sweep": sweep}

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    (out / "routing_sweep.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out / "routing_sweep.md").write_text(render(result), encoding="utf-8")
    best = max(sweep, key=lambda r: (r["routing_acc"], -r["unsafe"]))
    print(f"{len(rows)} tickets. Must-not violations at every setting: "
          f"{max(r['must_not'] for r in sweep)}. Text-only routing ceiling "
          f"{result['label_consistency']['routing_accuracy_ceiling_text_only']:.1%}.")
    print(f"Highest routing accuracy {best['routing_acc']:.1%} at confidence ≥ "
          f"{best['confidence']:.2f}, retrieval ≥ {best['retrieval_score']:.2f} "
          f"({best['auto']} auto, {best['unsafe']} unsafe).")
    print(f"Table: {out / 'routing_sweep.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
