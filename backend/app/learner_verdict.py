"""Conservative document-only guards; paragraph and sentence scores stay raw."""

from collections.abc import Callable
from dataclasses import replace
from statistics import median

from app.aggregate import AggregateResult
from app.calibration_fit import DEFAULT_HIGH, DEFAULT_LOW


def guard_verdict(
    result: AggregateResult,
    lang: str,
    calibration: dict,
    genre: str | None,
    sentence_reviews: Callable[[], list[dict]],
    *,
    long_document: dict[str, int] | None = None,
) -> tuple[AggregateResult, dict | None]:
    if result.verdict != "high":
        return result, None
    reason = None
    if long_document is not None:
        reason = {
            "code": "long_document_high_guard",
            "observed": long_document["length"],
            "threshold": long_document["threshold"],
            "note": "本报告来自超出原长度范围的文档。长文档已分段评分，但整篇较高档尚未验证，保守标为不确定；原始分数和段落档位不变。",
        }
    elif (
        lang == "zh"
        and genre != "paper"
        and not calibration["applied"]
        and calibration["low"] == DEFAULT_LOW
        and calibration["high"] == DEFAULT_HIGH
        and result.confidence == "medium"
        and result.score < 0.925
    ):
        reason = {
            "code": "zh_medium_high_guard",
            "observed": result.score,
            "threshold": 0.925,
            "note": "中文默认非论文检测：中等充分度的全文分数未达 92.5%，保守降为不确定；原始分数和段落档位不变。",
        }
    elif lang == "en":
        scores = [
            s["score"] for p in sentence_reviews() for s in p["sentences"] if s["score"] is not None
        ]
        value = median(scores) if scores else None
        if value is None or value < 0.30:
            reason = {
                "code": "en_sentence_median_guard",
                "observed": value,
                "threshold": 0.30,
                "scored_sentences": len(scores),
                "note": "英文逐句复核的分数中位数未达 30%（或没有可评分句子），全文保守降为不确定；原始分数和段落档位不变。",
            }
    if reason is None:
        return result, None
    return replace(result, verdict="uncertain"), dict(
        reason, original_verdict="high", verdict="uncertain"
    )
