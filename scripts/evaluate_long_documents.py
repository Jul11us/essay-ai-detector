"""Score long-document manifests in-process with the real models, recording verdict features.

The long-document high guard is bypassed so the raw verdict and the existing short-document
guards (zh medium, en sentence median) can be measured on documents beyond the old limit.
Records hold ids, labels and numbers only, never text. Resumes from an existing output file.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from statistics import median

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

import app.pipeline as pipeline  # noqa: E402
from app.errors import DetectError  # noqa: E402
from app.loader import ModelHub  # noqa: E402
from app.calibration_fit import DEFAULT_HIGH  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = [
        json.loads(line)
        for line in args.manifest.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    done = set()
    if args.out.exists():
        done = {
            json.loads(line)["id"]
            for line in args.out.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
    hub = ModelHub()
    hub.load_in_background()
    while True:
        try:
            hub.assert_ready("en")
            hub.assert_ready("zh")
            break
        except DetectError:
            time.sleep(2)
    original = pipeline.guard_verdict
    record: dict = {}

    def guard(result, lang, calibration, genre, sentence_reviews, *, long_document=None):
        record["raw_verdict"] = result.verdict
        agg, adjustment = original(
            result, lang, calibration, genre, sentence_reviews, long_document=None
        )
        record["short_guard"] = adjustment["code"] if adjustment else None
        if lang == "en" and result.verdict == "high":
            scores = [
                s["score"]
                for p in sentence_reviews()
                for s in p["sentences"]
                if s["score"] is not None
            ]
            record["sentence_median"] = median(scores) if scores else None
            record["scored_sentences"] = len(scores)
        return agg, adjustment

    pipeline.guard_verdict = guard
    with args.out.open("a", encoding="utf-8") as out:
        for row in rows:
            if row["id"] in done:
                continue
            record.clear()
            text = (args.manifest.parent / row["file"]).read_text(encoding="utf-8")
            started = time.monotonic()
            base = {
                k: row.get(k)
                for k in ("id", "lang", "label", "source", "domain", "split", "group_id")
            }
            try:
                result = pipeline.run_detect(
                    row["lang"],
                    text,
                    None,
                    None,
                    hub.score,
                    model_revision=hub.revisions.get(row["lang"]),
                    score_many=hub.score_many,
                )
            except DetectError as exc:
                out.write(json.dumps({**base, "error": exc.code}) + "\n")
                out.flush()
                continue
            segment_scores = [p["score"] for p in result["paragraphs"]]
            out.write(
                json.dumps(
                    {
                        **base,
                        **record,
                        "score": result["score"],
                        "confidence": result["confidence"],
                        "mixed_variance": result["mixed_variance"],
                        "document_length": result["document_length"],
                        "long_document": "long_document" in result,
                        "segments": len(segment_scores),
                        "high_segment_share": sum(s >= DEFAULT_HIGH for s in segment_scores)
                        / len(segment_scores),
                        "segment_median": median(segment_scores),
                        "short_rules_verdict": result["verdict"],
                        "seconds": round(time.monotonic() - started, 1),
                    }
                )
                + "\n"
            )
            out.flush()
            print(row["id"], record.get("raw_verdict"), result["score"], flush=True)


if __name__ == "__main__":
    main()
