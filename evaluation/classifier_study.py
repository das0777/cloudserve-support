"""Cross-validated quality of the classifier on the development set (B-06, T-04).

    python -m evaluation.classifier_study --output evaluation/results/classifier_study

Grouped 5-fold cross-validation: tickets whose body text is identical (after the same
normalisation as the seen/novel split) are always in the same fold. The development set has
only 215 distinct bodies among 500 tickets, so ungrouped CV would test the model on text it
was trained on and overstate accuracy (99.8% ungrouped vs ~95% grouped for intent).

Writes classifier_study.json and classifier_study.md with, per head (intent, urgency):
accuracy, majority-class baseline, per-class precision/recall, a calibration table
(confidence bucket → actual accuracy, T-04 requires each bucket within 5 points), and for
intent a floor table (how many tickets a given INTENT_FLOOR would send to fallback, and the
accuracy of the rest). It measures; choosing the floor is the project owner's decision.
"""
from __future__ import annotations

import argparse
import json
import warnings
from collections import Counter
from pathlib import Path

import numpy as np

from cloudserve.classify import HEADS, build_estimator, embed, load_training
from evaluation.harness import body_key

FLOORS = (0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90)
BUCKETS = np.linspace(0, 1, 11)
TOLERANCE = 0.05
MIN_BUCKET = 10             # buckets smaller than this are reported but not judged


def grouped_cv_proba(X, y, groups, head, seed=0):
    from sklearn.model_selection import StratifiedGroupKFold, cross_val_predict
    cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        est = build_estimator(head)
        P = cross_val_predict(est, X, y, cv=cv, groups=groups, method="predict_proba")
    return P, np.array(sorted(set(y)))


def calibration_table(conf, correct) -> list[dict]:
    rows = []
    for lo, hi in zip(BUCKETS[:-1], BUCKETS[1:]):
        m = (conf > lo) & (conf <= hi) if lo > 0 else (conf >= lo) & (conf <= hi)
        n = int(m.sum())
        if not n:
            continue
        mc, acc = float(conf[m].mean()), float(correct[m].mean())
        rows.append({"bucket": f"{lo:.1f}–{hi:.1f}", "n": n, "mean_confidence": round(mc, 3),
                     "accuracy": round(acc, 3), "gap": round(acc - mc, 3),
                     "within_tolerance": abs(acc - mc) <= TOLERANCE if n >= MIN_BUCKET else None})
    return rows


def head_report(y, P, classes) -> dict:
    y = np.asarray(y)
    pred, conf = classes[P.argmax(1)], P.max(1)
    correct = pred == y
    per = {}
    for c in classes:
        tp = int(((pred == c) & (y == c)).sum())
        np_, nt = int((pred == c).sum()), int((y == c).sum())
        per[str(c)] = {"precision": round(tp / np_, 4) if np_ else None,
                       "recall": round(tp / nt, 4) if nt else None, "support": nt}
    weights = np.array([((conf > lo) & (conf <= hi)).mean()
                        for lo, hi in zip(BUCKETS[:-1], BUCKETS[1:])])
    gaps = np.array([abs(correct[(conf > lo) & (conf <= hi)].mean() -
                         conf[(conf > lo) & (conf <= hi)].mean())
                     if ((conf > lo) & (conf <= hi)).any() else 0.0
                     for lo, hi in zip(BUCKETS[:-1], BUCKETS[1:])])
    confusions = Counter((str(t), str(p)) for t, p in zip(y, pred) if t != p)
    return {
        "n": len(y),
        "accuracy": round(float(correct.mean()), 4),
        "majority_baseline": round(Counter(y).most_common(1)[0][1] / len(y), 4),
        "macro_precision": round(float(np.mean([v["precision"] or 0 for v in per.values()])), 4),
        "macro_recall": round(float(np.mean([v["recall"] or 0 for v in per.values()])), 4),
        "expected_calibration_error": round(float((weights * gaps).sum()), 4),
        "calibration": calibration_table(conf, correct),
        "per_class": per,
        "top_confusions": [{"label": t, "predicted": p, "n": n}
                           for (t, p), n in confusions.most_common(10)],
        "_conf": conf, "_correct": correct,
    }


def floor_table(conf, correct) -> list[dict]:
    out = []
    for f in FLOORS:
        keep = conf >= f
        out.append({"floor": f, "fallback_share": round(float((~keep).mean()), 4),
                    "accuracy_above_floor": round(float(correct[keep].mean()), 4)
                    if keep.any() else None})
    return out


def render(results: dict) -> str:
    L = ["# Classifier study (grouped 5-fold cross-validation, development set)", ""]
    for head, r in results.items():
        L += [f"## {head}", "",
              f"Accuracy **{r['accuracy']:.1%}** (majority-class baseline {r['majority_baseline']:.1%}); "
              f"macro precision {r['macro_precision']:.1%}, macro recall {r['macro_recall']:.1%}; "
              f"expected calibration error {r['expected_calibration_error']:.1%}. n = {r['n']}.", "",
              "### Calibration (T-04: each bucket with n ≥ 10 within 5 points)", "",
              "| Confidence | n | Mean confidence | Accuracy | Gap | Within 5 pts |", "|---|---|---|---|---|---|"]
        for row in r["calibration"]:
            ok = {True: "yes", False: "**no**", None: "n < 10"}[row["within_tolerance"]]
            L.append(f"| {row['bucket']} | {row['n']} | {row['mean_confidence']:.3f} | "
                     f"{row['accuracy']:.3f} | {row['gap']:+.3f} | {ok} |")
        if "floor" in r:
            L += ["", "### Intent floor", "", "| Floor | Sent to fallback | Accuracy of the rest |",
                  "|---|---|---|"]
            L += [f"| {row['floor']:.2f} | {row['fallback_share']:.1%} | "
                  f"{row['accuracy_above_floor']:.1%} |" for row in r["floor"]]
        L += ["", "### Per class", "", "| Class | Precision | Recall | Support |", "|---|---|---|---|"]
        fmt = lambda v: "n/a" if v is None else f"{v:.1%}"
        L += [f"| {c} | {fmt(s['precision'])} | {fmt(s['recall'])} | {s['support']} |"
              for c, s in r["per_class"].items()]
        if r["top_confusions"]:
            L += ["", "### Most common confusions", "", "| Label | Predicted | n |", "|---|---|---|"]
            L += [f"| {c['label']} | {c['predicted']} | {c['n']} |" for c in r["top_confusions"]]
        L.append("")
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evaluation.classifier_study")
    ap.add_argument("--input", default=None, help="labelled tickets (default: development set)")
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)

    texts, labels = load_training(Path(args.input)) if args.input else load_training()
    keys = [body_key(t.split("\n\n", 1)[-1]) for t in texts]
    gid = {k: i for i, k in enumerate(dict.fromkeys(keys))}
    groups = np.array([gid[k] for k in keys])
    X = embed(texts)

    results = {}
    for head in HEADS:
        P, classes = grouped_cv_proba(X, np.array(labels[head]), groups, head)
        r = head_report(labels[head], P, classes)
        if head == "intent":
            r["floor"] = floor_table(r["_conf"], r["_correct"])
        results[head] = r
    for r in results.values():
        r.pop("_conf"), r.pop("_correct")
    results["_meta"] = {"tickets": len(texts), "distinct_bodies": len(gid),
                        "settings": HEADS, "cv": "StratifiedGroupKFold(5), groups = identical body"}

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    (out / "classifier_study.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    heads = {h: results[h] for h in HEADS}
    (out / "classifier_study.md").write_text(render(heads), encoding="utf-8")
    for h, r in heads.items():
        bad = [row["bucket"] for row in r["calibration"] if row["within_tolerance"] is False]
        print(f"{h:<8} accuracy {r['accuracy']:.1%} (baseline {r['majority_baseline']:.1%})  "
              f"ECE {r['expected_calibration_error']:.1%}  "
              f"buckets outside 5 pts: {', '.join(bad) or 'none'}")
    print(f"Report: {out / 'classifier_study.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
