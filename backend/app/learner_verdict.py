"""Conservative document-only guards; paragraph and sentence scores stay raw."""

from collections.abc import Callable
from dataclasses import replace
from statistics import median

from app.aggregate import AggregateResult
from app.calibration_fit import DEFAULT_HIGH, DEFAULT_LOW

# 长文档整篇较高档的额外条件，见 docs/long-document-calibration.md。中文长论文的人类样本也满足这些条件，
# 中文长文档仍不判较高。
LONG_DOCUMENT_HIGH_LANGS = ("en",)
LONG_DOCUMENT_HIGH_MIN_SCORE = 0.90
LONG_DOCUMENT_HIGH_MIN_SEGMENT_SHARE = 0.70
# 中文默认非论文检测的整篇较高门槛（中文 T）。最初只用于中等充分度；高充分度沿用同一门槛，
# 见 docs/benchmark.md「高充分度中文作文」。
ZH_DOCUMENT_HIGH_MIN_SCORE = 0.925


def high_segment_share(result: AggregateResult) -> float:
    """原始分达到较高门槛的评分段占比；按段计数，不按字数加权。"""
    if not result.paragraphs:
        return 0.0
    return sum(p.score >= DEFAULT_HIGH for p in result.paragraphs) / len(result.paragraphs)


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
    share = high_segment_share(result) if long_document is not None else None
    if long_document is not None and (
        lang not in LONG_DOCUMENT_HIGH_LANGS
        or result.score < LONG_DOCUMENT_HIGH_MIN_SCORE
        or share < LONG_DOCUMENT_HIGH_MIN_SEGMENT_SHARE
    ):
        reason = {
            "code": "long_document_high_guard",
            "observed": long_document["length"],
            "threshold": long_document["threshold"],
            "score": result.score,
            "min_score": LONG_DOCUMENT_HIGH_MIN_SCORE,
            "high_segment_share": round(share, 4),
            "min_high_segment_share": LONG_DOCUMENT_HIGH_MIN_SEGMENT_SHARE,
            "note": (
                f"本报告来自超出原长度范围的文档。英文长文档整篇较高需要全文分数至少 {LONG_DOCUMENT_HIGH_MIN_SCORE:.0%}，"
                f"且至少 {LONG_DOCUMENT_HIGH_MIN_SEGMENT_SHARE:.0%} 的评分段达到较高；本篇未同时满足，保守标为不确定；原始分数和段落档位不变。"
                if lang in LONG_DOCUMENT_HIGH_LANGS
                else "本报告来自超出原长度范围的中文文档。中文长文档的整篇较高未通过验证（人类长论文也会得到高分），"
                "保守标为不确定；原始分数和段落档位不变。"
            ),
        }
    elif (
        lang == "zh"
        and genre != "paper"
        and not calibration["applied"]
        and calibration["low"] == DEFAULT_LOW
        and calibration["high"] == DEFAULT_HIGH
        and result.confidence in ("medium", "high")
        and result.score < ZH_DOCUMENT_HIGH_MIN_SCORE
    ):
        medium = result.confidence == "medium"
        reason = {
            "code": "zh_medium_high_guard" if medium else "zh_high_sufficiency_guard",
            "observed": result.score,
            "threshold": ZH_DOCUMENT_HIGH_MIN_SCORE,
            "note": f"中文默认非论文检测：{'中等' if medium else '高'}充分度的全文分数未达 92.5%，"
            "保守降为不确定；原始分数和段落档位不变。",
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
