from __future__ import annotations

from collections.abc import Callable
from math import isfinite
from typing import NamedTuple

from app.aggregate import aggregate, paragraph_verdict
from app.calibration import resolve_calibration
from app.errors import DISCLAIMER, DetectError
from app.explain import basis, reading, review_outlook
from app.extract import ExtractedText, extract_from_bytes
from app.language import check_language
from app.length import SENTENCE_REVIEW_MAX_CHARS, check_length, count_chars
from app.learner_verdict import guard_verdict
from app.markers import find_markers
from app.model_artifacts import MODEL_IDS
from app.paragraphs import prepare_scoring_text, split_paragraphs_with_joins
from app.rhythm import measure_rhythm
from app.second_opinion import REVIEW_THRESHOLD
from app.sentences import MAX_SENTENCES, MIN_SENTENCE_CHARS, highlight_level, split_sentences

ScoreFn = Callable[[str, str], float]
ScoreManyFn = Callable[[list[str], str], list[float]]
_MIN_PACKED_QUERIES = 16
_MAX_PACKED_QUERIES = 128


def require_lang(lang: object) -> str:
    """在碰模型之前先校验语言，否则 `lang=fr` 会先撞上 models_not_ready 的 503。"""
    if lang not in {"zh", "en", "bi"}:
        raise DetectError("lang_required")
    return str(lang)


def run_detect(
    lang: str | None,
    text: str | None,
    filename: str | None,
    file_bytes: bytes | None,
    score_fn: ScoreFn,
    *,
    length_floor: int | None = None,
    model_revision: str | None = None,
    calibration_scope: str = "document",
    genre: str | None = None,
    extracted_override: ExtractedText | None = None,
    second_score_fn: Callable[[str], float | None] | None = None,
    score_many: ScoreManyFn | None = None,
) -> dict:
    lang = require_lang(lang)
    if extracted_override is not None:
        extracted = extracted_override
    elif file_bytes is not None:
        extracted = extract_from_bytes(filename or "upload.bin", file_bytes)
    else:
        raw = (text or "").strip()
        if not raw:
            raise DetectError("empty")
        extracted = ExtractedText(text=raw, natural_paragraphs=None)
    scored_text, scored_natural, ignored = prepare_scoring_text(
        extracted.text, extracted.natural_paragraphs
    )
    check_length(scored_text, lang, floor=length_floor)
    check_language(scored_text, lang)
    sections = split_paragraphs_with_joins(scored_text, lang, scored_natural)
    parts = [part for part, _ in sections]
    try:
        probs = [float(score_fn(p, lang)) for p in parts]
    except DetectError:
        raise
    except Exception as exc:
        raise DetectError("infer_failed") from exc
    model_id = MODEL_IDS[lang]
    calibration = resolve_calibration(
        lang, model_id, model_revision, count_chars("".join(parts)), scope=calibration_scope, genre=genre,
    )
    applied_genre = genre if calibration["applied"] else None
    agg = aggregate(
        parts, probs, lang, low=calibration["low"], high=calibration["high"],
        genre=applied_genre,
    )
    reviews = None

    def sentence_reviews() -> list[dict]:
        nonlocal reviews
        if reviews is None:
            if lang == "en" and score_many is not None and len(parts) > 1:
                reviews = _run_document_sentences(parts, score_fn, score_many)
            else:
                reviews = [run_sentences(lang, p, score_fn, score_many=score_many) for p in parts]
        return reviews

    agg, adjustment = guard_verdict(agg, lang, calibration, genre, sentence_reviews)
    outlook = review_outlook(agg)
    threshold_basis = basis(
        model_id, lang, low_score=calibration["low"], high_score=calibration["high"], genre=applied_genre,
    )
    interpretation = reading(agg, adjustment)
    result = {
        "score": agg.score,
        "verdict": agg.verdict,
        "confidence": agg.confidence,
        "mixed_variance": agg.mixed_variance,
        "char_count": agg.char_count,
        "word_count": agg.word_count,
        "model_id": model_id,
        "model_revision": model_revision,
        "calibration": calibration,
        "lang": lang,
        "explanation": "\n".join([threshold_basis, interpretation, calibration["note"]]),
        "basis": threshold_basis,
        "reading": interpretation,
        "verdict_adjustment": adjustment,
        "review_risk": outlook.risk,
        "review_label": outlook.label,
        "review": outlook.detail,
        "disclaimer": DISCLAIMER,
        "markers": find_markers(scored_text, lang),
        "rhythm": measure_rhythm(scored_text),
        "ignored": ignored,
        "paragraphs": [
            {
                "index": p.index,
                "excerpt": p.excerpt,
                "text": parts[p.index],
                "joins_previous": sections[p.index][1],
                "score": p.score,
                "verdict": p.verdict,
                "char_count": p.char_count,
                **({"sentences": reviews[p.index]["sentences"], "sentenceNote": reviews[p.index]["note"]} if reviews is not None else {}),
            }
            for p in agg.paragraphs
        ],
    }
    if lang == "en" and calibration_scope == "document" and agg.verdict == "low" and second_score_fn is not None:
        try:
            second_score = second_score_fn(scored_text)
            if second_score is None or not isfinite(second_score) or not 0 <= second_score <= 1:
                return result
        except DetectError as exc:
            if exc.code == "cancelled":
                raise
            return result
        except Exception:
            return result
        result["second_opinion_score"] = second_score
        result["paraphrase_review"] = second_score >= REVIEW_THRESHOLD
        if result["paraphrase_review"]:
            note = "Vanguard 原始分仍较低；可选英文第二模型提示需人工复核，因此整篇改为不确定。这不是 AI 生成证据。"
            result.update(
                verdict="uncertain", reading=note, review_risk="unclear",
                review_label="作业审查：英文第二模型建议复核", review=note,
                explanation="\n".join([threshold_basis, note, calibration["note"]]),
            )
    return result


# 单句分数 = min(单独一句, 连同前后各一句)。
# 单独一句太短，模型方差大，人写的短句偶尔会被打到 0.9 以上；
# 带上下文的那一路在周围都是人写时会把它拉下来。反过来不行：模型只要
# 窗口里有一句明显的 AI 句就几乎给满分，取平均会把邻句的人写句子也染高。
# 所以上下文只用来「否决」，不用来「抬高」。实测（Vanguard，三段样本）：
#   人写短句 single=0.88 ctx=0.31 → 0.31；紧挨 AI 句的人写句 single=0.10 ctx=1.00 → 0.10；
#   AI 句 single=1.00 ctx=0.87 → 0.87。平均的话后者会把人写句抬到 0.55。


def _context_window(pieces: list[str], i: int, lang: str) -> str:
    joiner = "" if lang == "zh" else " "
    return joiner.join(pieces[max(0, i - 1) : i + 2])


class _SentencePlan(NamedTuple):
    pieces: list[str]
    queries: list[str]
    pairs: dict[int, tuple[int, int]]
    capped: bool


def _plan_sentences(lang: str, text: str | None) -> _SentencePlan:
    if lang not in {"zh", "en"}:
        raise DetectError("lang_required")
    raw = (text or "").strip()
    if not raw:
        raise DetectError("empty")
    if count_chars(raw) > SENTENCE_REVIEW_MAX_CHARS:
        raise DetectError("too_long")
    pieces = split_sentences(raw)
    if not pieces:
        raise DetectError("empty")

    eligible = [i for i, piece in enumerate(pieces) if count_chars(piece) >= MIN_SENTENCE_CHARS]
    chosen = eligible[:MAX_SENTENCES]
    capped = len(eligible) > len(chosen)

    # 需要打分的文本去重：只有一句的段，「带上下文」就是它自己。
    queries: list[str] = []
    slot: dict[str, int] = {}
    pairs: dict[int, tuple[int, int]] = {}
    for i in chosen:
        keys = (pieces[i], _context_window(pieces, i, lang))
        ids = []
        for key in keys:
            if key not in slot:
                slot[key] = len(queries)
                queries.append(key)
            ids.append(slot[key])
        pairs[i] = (ids[0], ids[1])

    return _SentencePlan(pieces, queries, pairs, capped)


def _score_sentence_queries(
    queries: list[str], lang: str, score_fn: ScoreFn, score_many: ScoreManyFn | None
) -> list[float]:
    try:
        if score_many is not None:
            probs = [float(x) for x in score_many(queries, lang)]
        else:
            probs = [float(score_fn(q, lang)) for q in queries]
    except DetectError:
        raise
    except Exception as exc:
        raise DetectError("infer_failed") from exc
    if len(probs) != len(queries):
        raise DetectError("infer_failed")
    return probs


def _render_sentences(lang: str, plan: _SentencePlan, probs: list[float]) -> dict:
    pieces, _, pairs, capped = plan
    rows: list[dict] = []
    for i, piece in enumerate(pieces):
        if i not in pairs:
            rows.append({"text": piece, "score": None, "verdict": None, "highlight": None})
            continue
        single, ctx = pairs[i]
        prob = round(min(probs[single], probs[ctx]), 4)
        rows.append(
            {
                "text": piece,
                "score": prob,
                "verdict": paragraph_verdict(prob),
                "highlight": highlight_level(prob),
                "observations": find_markers(piece, lang),
            }
        )
    note = ""
    if capped:
        note = f"这一段只复核了前 {MAX_SENTENCES} 句，后面的句子没有单句分数。"
    return {"sentences": rows, "capped": capped, "note": note}


def run_sentences(
    lang: str,
    text: str | None,
    score_fn: ScoreFn,
    score_many: ScoreManyFn | None = None,
) -> dict:
    """给一段做逐句打分。不走整篇的最短长度，方便学生改完一句就看。"""
    plan = _plan_sentences(lang, text)
    probs = _score_sentence_queries(plan.queries, lang, score_fn, score_many)
    return _render_sentences(lang, plan, probs)


def _run_document_sentences(
    parts: list[str], score_fn: ScoreFn, score_many: ScoreManyFn
) -> list[dict]:
    reviews: list[dict] = []
    group: list[_SentencePlan] = []
    queries: list[str] = []

    def flush() -> None:
        nonlocal queries
        if len(group) == 1 or len(queries) < _MIN_PACKED_QUERIES:
            for plan in group:
                probs = _score_sentence_queries(plan.queries, "en", score_fn, score_many)
                reviews.append(_render_sentences("en", plan, probs))
        else:
            probs = _score_sentence_queries(queries, "en", score_fn, score_many)
            offset = 0
            for plan in group:
                end = offset + len(plan.queries)
                reviews.append(_render_sentences("en", plan, probs[offset:end]))
                offset = end
        group.clear()
        queries = []

    for part in parts:
        plan = _plan_sentences("en", part)
        if len(queries) + len(plan.queries) > _MAX_PACKED_QUERIES:
            flush()
        group.append(plan)
        queries.extend(plan.queries)
    if group:
        flush()
    return reviews
