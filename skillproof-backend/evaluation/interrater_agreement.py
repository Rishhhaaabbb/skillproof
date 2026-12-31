# Evaluation: Inter-rater agreement — Cohen's Kappa between human labels and LR model
"""
Measures agreement between:
  - Human-assigned tiers in labeled_profiles.csv  (the "ground truth rater")
  - LR model predictions on the same profiles     (the "model rater")

Cohen's Kappa κ interpretation:
  < 0.20  Slight
  0.21–0.40  Fair
  0.41–0.60  Moderate
  0.61–0.80  Substantial
  0.81–1.00  Almost perfect

Run from the skillproof-backend directory:
    python -m evaluation.interrater_agreement

Requires:
  - ml/lr_model.pkl to exist (run ml/train_lr_model.py first)
  - evaluation/labeled_profiles.csv with username,tier columns
  - Valid GITHUB_TOKEN in .env (uses TTL cache — cheap if already cached)
"""
from __future__ import annotations

import csv
import logging
import sys
import time
from pathlib import Path
from typing import List, Tuple

logger = logging.getLogger(__name__)


def _load_labels(csv_path: Path) -> List[Tuple[str, str]]:
    """Return [(username, tier), ...] from labeled_profiles.csv."""
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [
        (r["username"].strip(), r["tier"].strip())
        for r in rows
        if r.get("username", "").strip()
    ]


def run() -> float:
    """Compute and print Cohen's Kappa. Returns the kappa score."""
    csv_path = Path(__file__).parent / "labeled_profiles.csv"
    model_path = Path(__file__).parent.parent / "ml" / "lr_model.pkl"

    if not csv_path.exists():
        print("ERROR: labeled_profiles.csv not found.", file=sys.stderr)
        return 0.0

    if not model_path.exists():
        print(
            "ERROR: lr_model.pkl not found. Run 'python3 -m ml.train_lr_model' first.",
            file=sys.stderr,
        )
        return 0.0

    from dotenv import load_dotenv
    load_dotenv()

    from ml.feature_schema import FEATURE_NAMES
    from services.feature_extractor import FeatureExtractor
    from services.github_fetcher import GitHubFetcher
    from services.lr_scorer import LRScorer

    fetcher = GitHubFetcher()
    extractor = FeatureExtractor()
    scorer = LRScorer()

    if not scorer.is_available():
        print("ERROR: LR model loaded but not available.", file=sys.stderr)
        return 0.0

    labels = _load_labels(csv_path)
    print(f"\nLoaded {len(labels)} profiles. Computing predictions...\n")

    # Header
    print(f"{'Username':<26} {'Human':<10} {'Predicted':<12} {'Match'}")
    print("-" * 60)

    y_true: List[str] = []
    y_pred: List[str] = []
    skipped = 0

    for i, (username, human_tier) in enumerate(labels):
        try:
            github_data = fetcher.get_user_data(username)
            features = extractor.extract_all_features(github_data)
            lr_score, _ = scorer.score(features)

            if lr_score is None:
                print(f"{username:<26} {human_tier:<10} {'ERROR':<12} model returned None")
                skipped += 1
                continue

            # Map LR probability score → tier label (same thresholds as TPR)
            if lr_score >= 65:
                predicted_tier = "strong"
            elif lr_score >= 35:
                predicted_tier = "mid"
            else:
                predicted_tier = "beginner"

            match = "✓" if human_tier == predicted_tier else "✗"
            print(f"{username:<26} {human_tier:<10} {predicted_tier:<12} {match}")

            y_true.append(human_tier)
            y_pred.append(predicted_tier)

            if i < len(labels) - 1:
                time.sleep(0.3)  # polite delay — cache should make this fast

        except Exception as exc:
            print(f"{username:<26} {human_tier:<10} {'SKIP':<12} {str(exc)[:30]}")
            skipped += 1
            continue

    if len(y_true) < 5:
        print(f"\nToo few predictions ({len(y_true)}) to compute Kappa reliably.")
        return 0.0

    # Cohen's Kappa
    from sklearn.metrics import cohen_kappa_score, classification_report, confusion_matrix

    kappa = cohen_kappa_score(y_true, y_pred)

    # Percentage agreement
    matches = sum(1 for t, p in zip(y_true, y_pred) if t == p)
    pct_agreement = (matches / len(y_true)) * 100

    # Kappa interpretation
    if kappa < 0.20:
        interpretation = "Slight"
    elif kappa < 0.40:
        interpretation = "Fair"
    elif kappa < 0.60:
        interpretation = "Moderate"
    elif kappa < 0.80:
        interpretation = "Substantial"
    else:
        interpretation = "Almost Perfect"

    print("\n" + "=" * 60)
    print("INTER-RATER AGREEMENT RESULTS")
    print("=" * 60)
    print(f"  Profiles evaluated:  {len(y_true)}")
    print(f"  Profiles skipped:    {skipped}")
    print(f"  % Agreement:         {pct_agreement:.1f}%")
    print(f"  Cohen's Kappa (κ):   {kappa:.4f}  →  {interpretation}")
    print()

    # Confusion matrix
    labels_order = ["strong", "mid", "beginner"]
    present = sorted(set(y_true + y_pred), key=lambda x: labels_order.index(x) if x in labels_order else 99)
    cm = confusion_matrix(y_true, y_pred, labels=present)

    print("  Confusion Matrix (rows=human, cols=model):")
    header = "  " + " " * 12 + "  ".join(f"{l:>8}" for l in present)
    print(header)
    for label, row in zip(present, cm):
        print(f"  {label:<12}" + "  ".join(f"{v:>8}" for v in row))
    print()

    # Classification report
    print("  Classification Report:")
    report = classification_report(y_true, y_pred, labels=present, zero_division=0)
    for line in report.strip().split("\n"):
        print("  " + line)

    print("\n" + "=" * 60)
    print(f"  FINAL κ = {kappa:.4f}  ({interpretation})")
    print("=" * 60 + "\n")

    return kappa


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    kappa = run()
    # Exit 0 if κ ≥ 0.4 (Moderate or above), 1 otherwise
    sys.exit(0 if kappa >= 0.4 else 1)
