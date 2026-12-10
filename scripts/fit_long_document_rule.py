"""Report the long-document high rule on scored long documents (see docs/long-document-calibration.md).

Input is the JSONL written by evaluate_long_documents.py. A document ends high when its raw verdict is
high, the existing short-document guards keep it, and it meets the long-document score and segment-share
minimums. Prints per language/split counts with Wilson 95% intervals and every human document that would
end high, so the "no new human high" requirement is checked per document.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.learner_verdict import (  # noqa: E402
    LONG_DOCUMENT_HIGH_LANGS,
    LONG_DOCUMENT_HIGH_MIN_SCORE,
    LONG_DOCUMENT_HIGH_MIN_SEGMENT_SHARE,
)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if not n:
        return 0.0, 1.0
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def final_high(row: dict, min_score: float, min_share: float, langs: tuple[str, ...]) -> bool:
    return (
        row["lang"] in langs
        and row["raw_verdict"] == "high"
        and row["short_guard"] is None
        and row["score"] >= min_score
        and row["high_segment_share"] >= min_share
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scores", type=Path)
    parser.add_argument("--min-score", type=float, default=LONG_DOCUMENT_HIGH_MIN_SCORE)
    parser.add_argument("--min-share", type=float, default=LONG_DOCUMENT_HIGH_MIN_SEGMENT_SHARE)
    parser.add_argument(
        "--langs",
        nargs="+",
        default=list(LONG_DOCUMENT_HIGH_LANGS),
        help="languages whose long documents may end high (default: the backend's)",
    )
    args = parser.parse_args()
    rows = [
        json.loads(line)
        for line in args.scores.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rejected = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    groups = defaultdict(list)
    for row in rows:
        groups[(row["lang"], row["split"], row["label"])].append(row)
    print(
        f"rejected by the detector (no verdict): {len(rejected)} {[(r['id'], r['error']) for r in rejected]}"
    )
    print(
        f"rule: langs {args.langs}, score >= {args.min_score}, high-segment share >= {args.min_share}"
    )
    print("lang split       label   n  raw-high  final-high  rate  wilson95")
    for (lang, split, label), items in sorted(groups.items()):
        raw = sum(r["raw_verdict"] == "high" for r in items)
        k = sum(final_high(r, args.min_score, args.min_share, tuple(args.langs)) for r in items)
        lo, hi = wilson(k, len(items))
        print(
            f"{lang:4} {split:11} {label:5} {len(items):3} {raw:8} {k:11}  {k / len(items):.3f}  [{lo:.3f}, {hi:.3f}]"
        )
    humans = [r for r in rows if r["label"] == "human"]
    flagged = [
        r["id"] for r in humans if final_high(r, args.min_score, args.min_share, tuple(args.langs))
    ]
    print(f"human documents ending high: {len(flagged)} {flagged}")
    for label in ("human", "ai"):
        items = [r for r in rows if r["label"] == label]
        if items:
            print(
                f"{label}: max score {max(r['score'] for r in items):.4f}, "
                f"max high-segment share {max(r['high_segment_share'] for r in items):.3f}"
            )
    return 1 if flagged else 0


if __name__ == "__main__":
    raise SystemExit(main())
