"""The experimental fallback must help back-translations without adding learner reviews."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from evaluate_paraphrase import BACK, freeze_threshold, joined_scores, summarize  # noqa: E402


def row(kind, value=None, *, source="DetectRL", base="low", openai="low"):
    result = dict(
        kind=kind,
        source=source,
        vanguard=base,
        openai=openai,
        scored_chars=500,
        vanguard_guard=False,
    )
    if value is not None:
        result.update(value=value, truncated=False, seconds=1)
    return result


def test_freeze_maximizes_back_translation_rescue_then_other_ai_and_safety():
    rows = [
        row("human", 0.5, source="ELLIPSE"),
        row("human", 0.6, source="PERSUADE"),
        row(BACK, 0.59),
        row(BACK, 0.83),
        row(BACK, 0.9),
        row("other_ai", 0.81),
    ]
    assert freeze_threshold(rows) == 0.81
    assert freeze_threshold(rows + [row("human", 0.9, source="Ghostbuster")]) is None
    assert freeze_threshold([row("other_ai", 0.8)]) is None


def test_frozen_rule_changes_only_low_to_uncertain_and_counts_new_reviews_by_corpus():
    result = summarize(
        [
            row("human", 0.85, source="ELLIPSE"),
            row("human", 0.74, source="PERSUADE"),
            row(BACK, 0.76),
            row(BACK, base="low", openai="uncertain"),
            row("human", source="ELLIPSE", base="high", openai="high"),
        ],
        0.75,
    )["cohorts"]
    assert result[BACK]["openai_low"] == 1
    assert result[BACK]["fallback_uncertain"] == 2
    assert result["ELLIPSE"]["fallback_high"] == result["ELLIPSE"]["vanguard_high"] == 1
    assert result["ELLIPSE"]["new_high"] == 0
    assert result["ELLIPSE"]["new_review_vs_openai"] == 1
    assert result["PERSUADE"]["new_review_vs_openai"] == 0


def test_incomplete_candidate_scores_are_not_a_safety_pass(tmp_path):
    (tmp_path / "dev-baseline.jsonl").write_text(
        json.dumps({"id": "essay", "openai": "low"}) + "\n"
    )
    score_file = tmp_path / "dev-desklib.jsonl"
    score_file.write_text("")
    with pytest.raises(ValueError, match="Incomplete scores"):
        joined_scores(tmp_path, "dev", "desklib")
    score_file.write_text(json.dumps({"id": "essay"}) + "\n")
    with pytest.raises(ValueError, match="Invalid scores"):
        joined_scores(tmp_path, "dev", "desklib")
