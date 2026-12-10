"""Run the document-level English paraphrase study without changing detector behavior."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import tarfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter

import prepare_english_benchmark as en
import prepare_secondary_school_benchmark as school

ROOT = Path(__file__).resolve().parents[1]
OUT = en.PRIVATE_ROOT / "paraphrase-v3"
MODELS = ROOT / "experiments" / "models"
SEED = 20261206
BACK = "paraphrase_back_translation_llm"
KINDS = (BACK, "paraphrase_dipper_llm", "paraphrase_polish_llm", "other_ai", "human")
OLD_SEED = 20261119
MODEL_SPECS = {
    "desklib": ("c024a1704c65f5a4bffeda58745c58fc0ed67d6ca07b158b068a257238815265", 0.5),
    "tropa-mini": ("4a1561fadf44ec72934edd6158ff8c76e9388ade1384dbeeea6eb15f93251087", 0.976),
}
GRID = tuple(i / 100 for i in range(1, 100)) + (0.995, 0.999, 0.9999)
sys.path.insert(0, str(ROOT / "backend"))


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def json_lines(path):
    return list(map(json.loads, path.read_text(encoding="utf-8").splitlines()))


def prepare(out):
    from app.model_artifacts import matches_sha256

    raw = out / "raw"
    checksums = {
        "ellipse_train.csv": en.FILES["ellipse_train.csv"]["sha256"],
        "ELLIPSE_Final_github_test.csv": "7e990c6392a9df9554d15bdd22f0b568d19095cd6676ad39cb1eaa69c977ed7a",
        school.DATA_FILE: school.FILES[school.DATA_FILE]["sha256"],
        "detectrl_arxiv_train.json": "84bd2ee0344bb55cef541900eb30ef9f9c5175822b59a057429fdb88d24994ef",
        "detectrl_arxiv_test.json": en.FILES["detectrl_arxiv_test.json"]["sha256"],
        "../ghostbuster.tar.gz": "65312a43a6a07cbaa9346641281cf695afba4918de4eb7a4fb14f4498a87fe0f",
    }
    for name, sha in checksums.items():
        if not matches_sha256(raw / name, sha):
            raise ValueError(f"Missing or incorrect source: {raw / name}")

    rows = {"dev": [], "test": []}
    used = set()

    def add(split, source, key, text, group, kind="human"):
        normalized = school.normalized(text)
        if not en.eligible(text) or normalized in used:
            return False
        used.add(normalized)
        rows[split].append(
            dict(id=f"{source}:{key}", source=source, group=group, kind=kind, text=text)
        )
        return True

    def order(source, key):
        return en.order_key(SEED, source, key)

    ellipse = {
        "dev": list(csv_rows(raw / "ellipse_train.csv")),
        "test": list(csv_rows(raw / "ELLIPSE_Final_github_test.csv")),
    }
    test_ids = {r["text_id_kaggle"] for r in ellipse["test"]}
    persuade = school.unique_essays(csv_rows(raw / school.DATA_FILE))
    p_prompts = {school.prompt_key(r["prompt_name"]) for r in persuade if r["ell_status"] == "No"}
    e_prompts = {school.prompt_key(r["prompt"]) for r in ellipse["dev"]}
    shared = sorted(p_prompts & e_prompts, key=lambda p: order("prompt", p))
    other = sorted(e_prompts - p_prompts, key=lambda p: order("prompt", p))
    dev_prompts = set(shared[:3] + other[::2])
    for split, n in (("dev", 80), ("test", 120)):
        pool = sorted(ellipse[split], key=lambda r: order("ellipse", r["text_id_kaggle"]))
        count = 0
        for r in pool:
            prompt = school.prompt_key(r["prompt"])
            if (prompt in dev_prompts) != (split == "dev") or (
                split == "dev" and r["text_id_kaggle"] in test_ids
            ):
                continue
            count += add(split, "ELLIPSE", r["text_id_kaggle"], r["full_text"], prompt)
            if count == n:
                break
        if count != n:
            raise ValueError(f"Insufficient ELLIPSE {split} essays: {count}")

    exclude = {
        school.digest(school.normalized(r["full_text"]))
        for cohort in ellipse.values()
        for r in cohort
    }
    for r in school.select(persuade, dev_prompts, exclude, per_split=80, seed=SEED):
        if not add(r["split"], "PERSUADE", r["essay_id_comp"], r["full_text"], r["prompt_key"]):
            raise ValueError("Ineligible or duplicate PERSUADE sample after source preparation")

    ghost_quotas = {
        k: n for k, n in en.DEFAULT_QUOTAS.items() if k[0] == "ghostbuster" and k[1] == "pairs"
    }
    prefix = f"ghostbuster-data-{en.GHOSTBUSTER_COMMIT}/essay"
    with tarfile.open(out / "ghostbuster.tar.gz") as archive:
        ghost_texts = {}
        for member in archive:
            if (
                member.isfile()
                and member.name.startswith((f"{prefix}/human/", f"{prefix}/gpt/"))
                and member.name.endswith(".txt")
            ):
                path = Path(member.name)
                if path.stem.isdecimal():
                    with archive.extractfile(member) as stream:
                        ghost_texts[path.parent.name, int(path.stem)] = stream.read().decode(
                            "utf-8"
                        )
    old = en.select(
        out, ghost_quotas, OLD_SEED, fetch_ghost=lambda _, key, idx: ghost_texts[key, idx]
    )
    old_ids = {int(r["key"]) for r in old}
    texts = {idx: text for (key, idx), text in ghost_texts.items() if key == "human"}
    for split, inds, target in (
        ("dev", old_ids, 40),
        ("test", texts.keys() - old_ids, 80),
    ):
        for idx in sorted(inds, key=lambda idx: order("ghostbuster", idx)):
            add(split, "Ghostbuster", idx, texts[idx], f"ghostbuster:{idx}")
            if sum(r["source"] == "Ghostbuster" for r in rows[split]) == target:
                break
        else:
            raise ValueError(f"Insufficient Ghostbuster {split} essays")

    detect_quotas = {k: n for k, n in en.DEFAULT_QUOTAS.items() if k[0] == "detectrl"}
    old = en.select(out, detect_quotas, OLD_SEED)
    old_norm = {school.normalized(r["text"]) for r in old}
    detect_test = json.loads((raw / "detectrl_arxiv_test.json").read_text(encoding="utf-8"))
    all_test_norm = {school.normalized(r["text"]) for r in detect_test}
    detect_train = json.loads((raw / "detectrl_arxiv_train.json").read_text(encoding="utf-8"))
    for split, upstream, data, excluded, limits in (
        ("dev", "train", detect_train, all_test_norm, (48, 20, 20, 20, 50)),
        ("test", "test", detect_test, old_norm, (112, 32, 32, 40, 80)),
    ):
        counts = Counter()
        for i, r in sorted(enumerate(data), key=lambda item: order(upstream, item[0])):
            kind = (
                "human"
                if r["label"] == "human"
                else r["data_type"]
                if r["data_type"] in KINDS
                else "other_ai"
            )
            if (
                counts[kind] >= limits[KINDS.index(kind)]
                or school.normalized(r["text"]) in excluded
            ):
                continue
            if add(split, "DetectRL", f"{upstream}:{i}", r["text"], f"arxiv:{upstream}:{i}", kind):
                counts[kind] += 1
        if not all(counts[kind] for kind in KINDS):
            raise ValueError(f"Empty DetectRL {split} stratum: {counts}")

    if {r["group"] for r in rows["dev"]} & {r["group"] for r in rows["test"]}:
        raise ValueError("Development and test groups overlap")
    for split, records in rows.items():
        (out / f"{split}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
            encoding="utf-8",
        )
        print(split, dict(Counter(f"{r['source']}/{r['kind']}" for r in records)), flush=True)


def load_candidate(name):
    import torch
    from transformers import AutoConfig, AutoModel, AutoTokenizer, PreTrainedModel

    from app.loader import assert_clean_loading
    from app.model_artifacts import matches_sha256

    path = MODELS / name
    if not matches_sha256(path / "model.safetensors", MODEL_SPECS[name][0]):
        raise ValueError(f"Candidate weights failed hash check: {name}")
    is_tropa = name == "tropa-mini"

    class MeanPoolDetector(PreTrainedModel):
        config_class = AutoConfig
        _tied_weights_keys = {}

        @property
        def all_tied_weights_keys(self):
            return {}

        def __init__(self, config):
            super().__init__(config)
            self.model = AutoModel.from_config(config)
            self.classifier = torch.nn.Linear(config.hidden_size, 4 if is_tropa else 1)

        def forward(self, **inputs):
            h = self.model(**inputs).last_hidden_state
            mask = inputs["attention_mask"].unsqueeze(-1)
            return self.classifier((h * mask).sum(1) / mask.sum(1))

    config = AutoConfig.from_pretrained(path, local_files_only=True)
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    model, loading = MeanPoolDetector.from_pretrained(
        path,
        config=config,
        local_files_only=True,
        use_safetensors=True,
        output_loading_info=True,
    )
    assert_clean_loading(loading)
    model.float().eval()

    @torch.inference_mode()
    def score(text):
        start = perf_counter()
        truncated = len(tokenizer.encode(text, verbose=False)) > 768
        inputs = tokenizer(text, truncation=True, max_length=768, return_tensors="pt")
        logits = model(**inputs)[0]
        value = 1 - logits.softmax(-1)[0] if is_tropa else logits.sigmoid()[0]
        return dict(value=float(value), truncated=truncated, seconds=perf_counter() - start)

    return score


def score(out, split, model_name):
    import torch

    from app.loader import ModelHub
    from app.paragraphs import prepare_scoring_text
    from app.pipeline import run_detect

    torch.set_num_threads(int(os.getenv("OMP_NUM_THREADS", "2")))
    source = out / f"{split}.jsonl"
    rows = json_lines(source)
    baseline = model_name == "baseline"
    if baseline:
        hub = ModelHub()
        hub._load_vanguard()
        hub.loaded["en"] = True
        hub.second_opinion._load()
        hub.second_opinion.state = "ready"
        hub.second_opinion.enabled = True
    else:
        by_id = {r["id"]: r for r in json_lines(out / f"{split}-baseline.jsonl")}
        candidate = load_candidate(model_name)
    destination = out / f"{split}-{model_name}.jsonl"
    partial = destination.with_suffix(".part")
    with partial.open("w", encoding="utf-8") as stream:
        for i, row in enumerate(rows, 1):
            text = row.pop("text")
            if baseline:
                result = run_detect(
                    "en",
                    text,
                    None,
                    None,
                    hub.score,
                    model_revision=hub.revisions["en"],
                    score_many=hub.score_many,
                    second_score_fn=hub.second_opinion.score,
                )
                if hub.second_opinion.state != "ready":
                    raise RuntimeError("Production OpenAI second-opinion scoring failed")
                review = result.get("paraphrase_review", False)
                row.update(
                    vanguard="low" if review else result["verdict"],
                    openai=result["verdict"],
                    score=result["score"],
                    scored_chars=result["char_count"],
                    vanguard_guard=bool(result["verdict_adjustment"]),
                )
            elif by_id[row["id"]]["openai"] == "low":
                scored_text, _, _ = prepare_scoring_text(text.strip())
                row.update(candidate(scored_text))
            stream.write(json.dumps(row) + "\n")
            if i % 40 == 0:
                print(f"{split} {model_name}: {i}/{len(rows)}", flush=True)
    partial.replace(destination)


def joined_scores(out, split, name):
    baseline = json_lines(out / f"{split}-baseline.jsonl")
    scores = {r["id"]: r for r in json_lines(out / f"{split}-{name}.jsonl")}
    if scores.keys() != {r["id"] for r in baseline}:
        raise ValueError(f"Incomplete scores: {split}/{name}")
    rows = [
        dict(
            r,
            **{k: v for k, v in scores[r["id"]].items() if k in {"value", "seconds", "truncated"}},
        )
        for r in baseline
    ]
    if any(
        ("value" in r) != (r["openai"] == "low") or not 0 <= r.get("value", 0) <= 1 for r in rows
    ):
        raise ValueError(f"Invalid scores: {split}/{name}")
    return rows


def freeze_threshold(rows):
    """Strict review-only fallback: zero new human reviews and a back-translation gain."""

    def added(threshold, kind):
        return sum(r["kind"] == kind and r.get("value", -1) >= threshold for r in rows)

    eligible = [t for t in GRID if not added(t, "human") and added(t, BACK)]
    return max(
        eligible,
        key=lambda t: (added(t, BACK), sum(added(t, k) for k in KINDS[:-1]), t),
        default=None,
    )


def summarize(rows, threshold):
    counts = defaultdict(Counter)
    for r in rows:
        cohort = r["source"] if r["kind"] == "human" else r["kind"]
        tally = counts[cohort]
        old = r["openai"]
        upgraded = old == "low" and threshold is not None and r["value"] >= threshold
        new = "uncertain" if upgraded else old
        for stage, value in (("vanguard", r["vanguard"]), ("openai", old), ("fallback", new)):
            tally[f"{stage}_{value}"] += 1
        tally["new_high"] += new == "high" and r["vanguard"] != "high"
        tally["new_review_vs_openai"] += upgraded
        tally["n"] += 1
        tally["under400"] += r["scored_chars"] < 400
        tally["guard_demotions"] += r["vanguard_guard"]
        tally["truncated"] += r.get("truncated", False)
        tally["fallback_scored"] += "value" in r
    times = [r["seconds"] for r in rows if "seconds" in r]
    return {"cohorts": counts, "median_s": median(times), "p95_s": quantiles(times, n=100)[94]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare")
    scoring = sub.add_parser("score")
    scoring.add_argument("split", choices=("dev", "test"))
    scoring.add_argument("model", choices=("baseline", *MODEL_SPECS))
    sub.add_parser("freeze")
    sub.add_parser("report")
    args = parser.parse_args()
    out = args.out.resolve()
    if not out.is_relative_to(en.PRIVATE_ROOT.resolve()):
        parser.error("--out must be inside experiments/benchmark-private")
    frozen = out / "frozen.json"
    if args.command == "prepare":
        prepare(out)
    elif args.command == "score":
        if args.split == "test" and not frozen.exists():
            parser.error("Freeze on dev before scoring test")
        score(out, args.split, args.model)
    elif args.command == "freeze":
        thresholds = {
            name: freeze_threshold(joined_scores(out, "dev", name)) for name in MODEL_SPECS
        }
        with frozen.open("x", encoding="utf-8") as stream:
            json.dump(thresholds, stream, indent=2)
        print(frozen.read_text(encoding="utf-8"))
    elif args.command == "report":
        thresholds = json.loads(frozen.read_text(encoding="utf-8"))
        report = {}
        for name, (_, vendor) in MODEL_SPECS.items():
            report[name] = {}
            for split in ("dev", "test"):
                rows = joined_scores(out, split, name)
                report[name][split] = {
                    "frozen": summarize(rows, thresholds[name]),
                    "vendor": summarize(rows, vendor),
                }
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
