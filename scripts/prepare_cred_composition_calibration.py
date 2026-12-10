"""Prepare a C-ReD composition calibration split that is disjoint from the CI gate set.

The CI gate set (`prepare_cred_benchmark.py`) is a test split. Rules that change the
composition verdict must choose thresholds on other samples. This script takes the same pinned
C-ReD CSVs, applies the same PR #4 exclusions and coverage rule, then also excludes every prompt
(`original_id`) and title of the CI composition samples. Selection reads no model scores: a
fixed seed orders sample IDs by hash. Output stays git-ignored; texts must not be committed.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from prepare_cred_benchmark import (  # noqa: E402
    DEFAULT_EXCLUSIONS,
    GENERATORS,
    LICENSE_NOTE,
    PRIVATE_ROOT,
    REVISION,
    candidates,
    digest,
    exclude,
    fetch_source,
    load_exclusions,
    source_url,
)

SEED = "zh-composition-calibration-v1"
DEFAULT_CI = PRIVATE_ROOT / "accuracy-cred" / "manifest.jsonl"
DEFAULT_OUT = PRIVATE_ROOT / "cred-composition-calibration"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ci-manifest", type=Path, default=DEFAULT_CI)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--humans", type=int, default=0, help="0 = every eligible human sample")
    parser.add_argument("--ai-per-generator", type=int, default=50)
    args = parser.parse_args()
    out = args.out.resolve()
    if not out.is_relative_to(PRIVATE_ROOT.resolve()):
        parser.error("--out must be inside experiments/benchmark-private (git-ignored)")
    ci = [
        json.loads(line)
        for line in args.ci_manifest.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ci = [r for r in ci if r["domain"] == "composition"]
    if not ci:
        parser.error("CI manifest has no composition samples; run prepare_cred_benchmark.py first")
    ci_prompts = {r["original_id"] for r in ci}
    ci_titles = {r["title_sha256"] for r in ci}
    ci_hashes = {r["text_sha256"] for r in ci}

    exclusions = load_exclusions(DEFAULT_EXCLUSIONS)
    pools = {}
    for generator in ("human", *GENERATORS):
        path = fetch_source(out, "composition", generator)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = candidates(list(csv.DictReader(stream)), "composition", generator)
        pools["composition", generator] = rows
    pools = exclude(pools, exclusions)

    def eligible(row: dict) -> bool:
        return (
            row["coverage_qualified"]
            and row["original_id"] not in ci_prompts
            and row["title_sha256"] not in ci_titles
            and row["text_sha256"] not in ci_hashes
        )

    def order(rows: list[dict]) -> list[dict]:
        return sorted(rows, key=lambda r: digest(f"{SEED}:{r['id']}"))

    selected, seen_hashes = [], set()
    for generator in ("human", *GENERATORS):
        target = args.humans if generator == "human" else args.ai_per_generator
        titles: set[str] = set()
        added = 0
        for row in order([r for r in pools["composition", generator] if eligible(r)]):
            if row["text_sha256"] in seen_hashes or row["title_sha256"] in titles:
                continue
            selected.append(row)
            titles.add(row["title_sha256"])
            seen_hashes.add(row["text_sha256"])
            added += 1
            if target and added == target:
                break
        if target and added != target:
            raise ValueError(f"Insufficient eligible samples: {generator} ({added}/{target})")

    (out / "samples").mkdir(parents=True, exist_ok=True)
    records = []
    for row in selected:
        name = f"samples/{row['id']}.txt"
        (out / name).write_bytes(row["text"].encode("utf-8"))
        generator = row["generator"]
        records.append(
            {
                "id": row["id"],
                "file": name,
                "lang": "zh",
                "label": row["label"],
                "domain": "composition",
                "source": "C-ReD",
                "source_url": source_url("composition", generator),
                "dataset_revision": REVISION,
                "license": LICENSE_NOTE,
                "original_id": row["original_id"],
                "text_sha256": row["text_sha256"],
                "title_sha256": row["title_sha256"],
                "scored_chars": row["scored_chars"],
                "scored_parts": row["scored_parts"],
                "group_id": f"cred-composition-{row['title_sha256']}",
                "split": "calibration",
                "writer_group": "public_authors_unspecified" if generator == "human" else generator,
                "generated_model": None if generator == "human" else generator,
                "training_overlap": "unknown",
            }
        )
    manifest = out / "manifest.jsonl"
    manifest.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )
    summary = {
        "dataset_revision": REVISION,
        "seed": SEED,
        "license": LICENSE_NOTE,
        "split": "calibration",
        "selection": "composition only; PR #4 exclusions; CI composition prompts, titles and texts excluded; coverage qualified; seeded id order; no model scores; one sample per title per generator",
        "counts": dict(sorted(Counter(r["writer_group"] for r in records).items())),
        "ci_prompt_overlap": sum(r["original_id"] in ci_prompts for r in records),
        "ci_title_overlap": sum(r["title_sha256"] in ci_titles for r in records),
        "manifest_sha256": digest(manifest.read_bytes()),
    }
    (out / "preparation.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        print(f"C-ReD calibration preparation failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
