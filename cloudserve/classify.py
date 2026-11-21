"""Intent and urgency classifier (B-06, FR-02).

Sentence embeddings (all-MiniLM-L6-v2, the same model as retrieval) + logistic regression,
with probabilities calibrated by isotonic regression so that "0.9 confident" means right
about 90% of the time (T-04). Trained on the development tickets only; validation and hidden
tickets are never used for training.

    python -m cloudserve.classify train        # (re)train and save
    python -m cloudserve.classify predict "my webhooks stopped arriving"

The trained model is saved under storage/models/ and keyed by a fingerprint of the training
data and settings. If it is missing or stale it is retrained on first use (about 15 s), so a
clean checkout runs unattended.

Fallback (FR-02): if the text has too little content to classify, the model fails, or the
top intent's probability is below INTENT_FLOOR, the intent becomes `unclear_request`
(which the router always escalates) and `fallback=True`. The model's own guess is kept in
`predicted_intent` for the handoff.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from cloudserve.config import DATA_DIR, Settings, load_settings

TRAIN_PATH = DATA_DIR / "development_tickets.json"
FALLBACK_INTENT = "unclear_request"
N_ALTERNATIVES = 3
MIN_WORDS = 2               # fewer alphabetic words than this → too little to classify

# Chosen by grouped 5-fold cross-validation on the development set (identical texts kept in
# the same fold); see docs/decisions.md D-08 and evaluation/classifier_study.py.
HEADS = {
    "intent": {"C": 4.0, "calibration": "isotonic"},
    "urgency": {"C": 1.0, "calibration": "isotonic"},
}
_WORD = re.compile(r"[^\W\d_]{2,}")


@dataclass
class Classification:
    intent: str
    intent_confidence: float
    intent_alternatives: list = field(default_factory=list)   # [{"intent", "confidence"}]
    urgency: str = "medium"
    urgency_confidence: float = 0.0
    fallback: bool = False
    fallback_reason: str | None = None
    predicted_intent: str | None = None                       # model's guess, before fallback

    def to_dict(self) -> dict:
        return asdict(self)


class ClassifierError(RuntimeError):
    """The model could not be trained or loaded."""


# -- embeddings ------------------------------------------------------------------------

_EMBEDDER = None


def embed(texts: list[str]) -> np.ndarray:
    global _EMBEDDER
    if _EMBEDDER is None:
        from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
        _EMBEDDER = DefaultEmbeddingFunction()
    return np.asarray(_EMBEDDER(list(texts)), dtype=np.float32)


def has_enough_text(text: str) -> bool:
    return len(_WORD.findall(text or "")) >= MIN_WORDS


# -- training --------------------------------------------------------------------------

def load_training(path: Path = TRAIN_PATH) -> tuple[list[str], dict[str, list[str]]]:
    """Texts (built exactly as ingest builds Ticket.text) and labels per head."""
    from cloudserve.ingest import Ticket, ingest, load_raw
    raw = load_raw(path)
    texts, labels = [], {h: [] for h in HEADS}
    for r, t in zip(raw, ingest(raw)):
        lab = (r.get("labels") or {}) if isinstance(r, dict) else {}
        if isinstance(t, Ticket) and all(lab.get(h) for h in HEADS):
            texts.append(t.text)
            for h in HEADS:
                labels[h].append(lab[h])
    if not texts:
        raise ClassifierError(f"no labelled training tickets in {path}")
    return texts, labels


def build_estimator(head: str):
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.linear_model import LogisticRegression
    cfg = HEADS[head]
    base = LogisticRegression(C=cfg["C"], max_iter=3000)
    return CalibratedClassifierCV(base, method=cfg["calibration"], cv=5)


def fingerprint(texts: list[str], labels: dict[str, list[str]], embedding_model: str) -> str:
    import sklearn
    h = hashlib.sha256(json.dumps([embedding_model, sklearn.__version__, HEADS],
                                  sort_keys=True).encode())
    for i, t in enumerate(texts):
        h.update(f"\x00{t}\x00{'|'.join(labels[k][i] for k in HEADS)}".encode())
    return h.hexdigest()[:12]


class Classifier:
    VERSION = "1.0"

    def __init__(self, settings: Settings, train_path: Path = TRAIN_PATH):
        self.settings = settings
        self.train_path = train_path
        self.floor = settings.intent_floor
        self.models: dict = {}
        self.model_id: str | None = None

    @property
    def model_dir(self) -> Path:
        return self.settings.chroma_path.parent / "models"

    def load_or_train(self, force: bool = False) -> "Classifier":
        import joblib
        try:
            if self.settings.embedding_model != "all-MiniLM-L6-v2":
                raise ClassifierError("only all-MiniLM-L6-v2 is supported (decision D-03)")
            texts, labels = load_training(self.train_path)
            fp = fingerprint(texts, labels, self.settings.embedding_model)
            path = self.model_dir / f"classifier-{fp}.joblib"
            if path.exists() and not force:
                self.models = joblib.load(path)
            else:
                X = embed(texts)
                self.models = {h: build_estimator(h).fit(X, labels[h]) for h in HEADS}
                self.model_dir.mkdir(parents=True, exist_ok=True)
                for old in self.model_dir.glob("classifier-*.joblib"):
                    old.unlink()
                tmp = path.with_suffix(".tmp")
                joblib.dump(self.models, tmp)
                tmp.replace(path)          # never leave a half-written model behind
            self.model_id = fp
        except ClassifierError:
            raise
        except Exception as e:
            raise ClassifierError(f"classifier unavailable: {type(e).__name__}: {e}") from e
        return self

    # -- prediction --------------------------------------------------------------------
    def _ranked(self, head: str, x: np.ndarray) -> list[tuple[str, float]]:
        m = self.models[head]
        probs = m.predict_proba(x)[0]
        # Stable order: probability, then class name, so ties never reorder between runs.
        return sorted(((str(c), round(float(p), 4)) for c, p in zip(m.classes_, probs)),
                      key=lambda cp: (-cp[1], cp[0]))

    def classify(self, text: str) -> Classification:
        if not self.models:
            self.load_or_train()
        if not has_enough_text(text):
            return Classification(FALLBACK_INTENT, 0.0, fallback=True,
                                  fallback_reason="too little text to classify")
        x = embed([text])
        intents, urgencies = self._ranked("intent", x), self._ranked("urgency", x)
        (top, conf), alts = intents[0], intents[1:1 + N_ALTERNATIVES]
        c = Classification(
            intent=top, intent_confidence=conf, predicted_intent=top,
            intent_alternatives=[{"intent": i, "confidence": p} for i, p in alts],
            urgency=urgencies[0][0], urgency_confidence=urgencies[0][1])
        if conf < self.floor:
            c.intent, c.fallback = FALLBACK_INTENT, True
            c.fallback_reason = f"top intent {top} only {conf:.0%} likely (floor {self.floor:.0%})"
        return c


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cloudserve.classify")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("train", help="retrain from the development tickets and save")
    p = sub.add_parser("predict", help="classify one piece of text")
    p.add_argument("text")
    args = ap.parse_args(argv)
    clf = Classifier(load_settings())
    t = time.time()
    try:
        clf.load_or_train(force=args.cmd == "train")
    except ClassifierError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.cmd == "train":
        print(f"Trained classifier {clf.model_id} in {time.time() - t:.1f}s → {clf.model_dir}")
        return 0
    print(json.dumps(clf.classify(args.text).to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
