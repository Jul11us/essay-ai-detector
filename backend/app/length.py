import re

from app.errors import DetectError

_WS = re.compile(r"\s+", re.UNICODE)

# 原整篇上限也是长文档覆盖的起点。中文按去空白字符数，英文按词数。
ZH_MIN_CHARS = 150
ZH_MAX_CHARS = 10000
EN_MIN_CHARS = 200
EN_MAX_WORDS = 8000
# 新增长文档覆盖的正文字符与打分单元预算。
LONG_DOCUMENT_MAX_CHARS = 200_000
LONG_DOCUMENT_MAX_SEGMENTS = 1000
# 单段重测、中英分开时的摘要不套整篇下限，只要求够模型读一读。
SECTION_MIN_CHARS = 20
# 逐句复核一次最多接受的一段长度（去空白字符数）。
SENTENCE_REVIEW_MAX_CHARS = 8000
# 上传预览最多回传多少字符，完整正文不必发给前端。
PREVIEW_MAX_CHARS = 5000


def count_chars(text: str) -> int:
    return len(_WS.sub("", text))


def count_words(text: str) -> int:
    return len(text.split())


def check_length(
    text: str, lang: str, *, floor: int | None = None, allow_long_document: bool = False,
) -> dict[str, int] | None:
    """校验长度，超出原上限时记录长文档覆盖范围。"""
    n_chars = count_chars(text)
    short = "section_too_short" if floor is not None else "too_short"
    minimum = (ZH_MIN_CHARS if lang == "zh" else EN_MIN_CHARS) if floor is None else floor
    if n_chars < minimum:
        raise DetectError(short)
    length, threshold = (n_chars, ZH_MAX_CHARS) if lang == "zh" else (count_words(text), EN_MAX_WORDS)
    if length <= threshold:
        return None
    if not allow_long_document or len(text) > LONG_DOCUMENT_MAX_CHARS:
        raise DetectError("too_long")
    return {"length": length, "threshold": threshold}
