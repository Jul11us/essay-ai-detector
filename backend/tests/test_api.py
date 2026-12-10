import os

os.environ["DETECTOR_SKIP_LOAD"] = "1"

from fastapi.testclient import TestClient
import pytest

from app.length import LONG_DOCUMENT_MAX_CHARS, LONG_DOCUMENT_MAX_SEGMENTS, count_chars
from app.main import app, hub
from app.paragraphs import SEGMENT_CHARS
from app.sentences import split_sentences


def setup_function():
    hub.phase = "ready"
    hub.detail = "就绪"
    hub.loaded = {"zh": False, "en": True}
    hub.score = lambda text, lang: 0.33


def test_health():
    c = TestClient(app)
    r = c.get("/api/health")
    assert r.status_code == 200


@pytest.mark.parametrize(
    ("lang", "first", "last", "expected"),
    [
        ("zh", "甲" * 10500, "乙" * 3500, 0.25),
        ("en", "red fish. " * 4200, "blue cat. " * 1400, 0.25),
    ],
)
def test_detect_long_document_aggregates_bounded_segments(monkeypatch, lang, first, last, expected):
    seen = []

    def score(part, score_lang):
        assert score_lang == lang
        assert len(part) <= SEGMENT_CHARS[lang]
        seen.append(part)
        return float(part.startswith(last[0]))

    monkeypatch.setitem(hub.loaded, lang, True)
    monkeypatch.setattr(hub, "score", score)
    r = TestClient(app).post("/api/detect", json={"lang": lang, "text": first + "\n\n" + last})
    assert r.status_code == 200
    result = r.json()
    assert result["score"] == expected
    assert result["verdict"] == "low"
    assert result["char_count"] == count_chars(first + last)
    assert [p["text"] for p in result["paragraphs"]] == seen
    assert [p["index"] for p in result["paragraphs"]] == list(range(len(seen)))
    assert "".join("".join(seen).split()) == "".join((first + last).split())


def test_long_english_paragraph_preserves_sentence_boundaries(monkeypatch):
    first = "The lake was quiet."
    second = "We watched small ducks."
    text = f"{first} {second} " * 1100
    monkeypatch.setattr(hub, "score", lambda *_: 0.1)
    r = TestClient(app).post("/api/detect", json={"lang": "en", "text": text})
    assert r.status_code == 200
    parts = r.json()["paragraphs"]
    assert parts[0]["text"].startswith(f"{first} {second}")
    assert split_sentences(parts[0]["text"])[:2] == [first, second]


def test_long_document_reports_excluded_short_tail(monkeypatch):
    body = "甲" * 10400
    tail = "未完的结尾"
    monkeypatch.setitem(hub.loaded, "zh", True)
    monkeypatch.setattr(hub, "score", lambda *_: 0.1)
    r = TestClient(app).post("/api/detect", json={"lang": "zh", "text": body + tail})
    assert r.status_code == 200
    result = r.json()
    assert result["document_length"] == len(body + tail)
    assert result["char_count"] == len(body)
    assert result["ignored"] == [{"text": tail, "reason": "过短"}]


def test_long_chinese_document_stays_uncertain_when_every_segment_is_high(monkeypatch):
    monkeypatch.setitem(hub.loaded, "zh", True)
    monkeypatch.setattr(hub, "score", lambda *_: 0.99)
    r = TestClient(app).post("/api/detect", json={"lang": "zh", "text": "甲" * 10500})
    assert r.status_code == 200
    result = r.json()
    assert result["score"] == 0.99
    assert result["verdict"] == "uncertain"
    assert result["verdict_adjustment"]["code"] == "long_document_high_guard"
    assert result["verdict_adjustment"]["high_segment_share"] == 1.0
    assert "中文长文档" in result["verdict_adjustment"]["note"]


@pytest.mark.parametrize(
    ("lang", "text", "length", "threshold"),
    [
        ("en", "word " * 8200, 8200, 8000),
    ],
)
def test_long_document_high_when_long_rule_holds(monkeypatch, lang, text, length, threshold):
    monkeypatch.setitem(hub.loaded, lang, True)
    monkeypatch.setattr(hub, "score", lambda *_: 0.99)
    monkeypatch.setattr(hub, "score_many", lambda texts, _lang: [0.99] * len(texts))
    r = TestClient(app).post("/api/detect", json={"lang": lang, "text": text})
    assert r.status_code == 200
    result = r.json()
    assert result["score"] == 0.99
    assert result["verdict"] == "high"
    assert result["long_document"] == {"length": length, "threshold": threshold}
    assert result["verdict_adjustment"] is None


@pytest.mark.parametrize(
    ("lang", "high", "low", "repeats"),
    [
        ("zh", "甲" * 780, "乙" * 200, 2),
        ("en", "alpha " * 190, "omega " * 50, 7),
    ],
)
@pytest.mark.parametrize(
    ("high_score", "low_score", "share"),
    [
        (1.0, 0.70, 0.6),  # length-weighted score >= 90%, but only 60% of segments are high
        (0.85, 0.85, 1.0),  # every segment high, but the whole score is below 90%
    ],
)
def test_long_document_high_needs_score_and_segment_share(
    monkeypatch, lang, high, low, repeats, high_score, low_score, share
):
    text = "\n\n".join(([high.strip()] * 6 + [low.strip()] * 4) * repeats)
    monkeypatch.setitem(hub.loaded, lang, True)
    monkeypatch.setattr(
        hub, "score", lambda t, *_: high_score if t.startswith(high[:3]) else low_score
    )

    def unexpected_sentence_review(*_):
        pytest.fail("A long document failing the long-document rule needs no sentence review")

    monkeypatch.setattr(hub, "score_many", unexpected_sentence_review)
    r = TestClient(app).post("/api/detect", json={"lang": lang, "text": text})
    assert r.status_code == 200
    result = r.json()
    assert result["long_document"]
    assert result["verdict"] == "uncertain"
    assert result["verdict_adjustment"] | {"note": None} == {
        "code": "long_document_high_guard",
        "observed": result["long_document"]["length"],
        "threshold": result["long_document"]["threshold"],
        "score": result["score"],
        "min_score": 0.9,
        "high_segment_share": share,
        "min_high_segment_share": 0.7,
        "original_verdict": "high",
        "verdict": "uncertain",
        "note": None,
    }
    assert (result["score"] >= 0.9) == (share < 0.7)


@pytest.mark.parametrize(
    "text",
    [
        "甲" * (LONG_DOCUMENT_MAX_CHARS + 1),
        "\n\n".join(["甲" * 20] * (LONG_DOCUMENT_MAX_SEGMENTS + 1)),
    ],
)
def test_detect_rejects_long_document_over_work_budget(monkeypatch, text):
    def unexpected_score(*_):
        pytest.fail("Work budget must be checked before model inference")

    monkeypatch.setitem(hub.loaded, "zh", True)
    monkeypatch.setattr(hub, "score", unexpected_score)
    r = TestClient(app).post("/api/detect", json={"lang": "zh", "text": text})
    assert r.status_code == 400
    assert r.json()["error"] == "too_long"


def test_preview_extracts_file_without_model():
    hub.loaded = {"zh": False, "en": False}
    c = TestClient(app)
    r = c.post(
        "/api/preview",
        files={
            "file": (
                "essay.txt",
                "First paragraph.\n\nSecond paragraph.".encode("utf-8"),
                "text/plain",
            )
        },
    )
    assert r.status_code == 200
    assert r.json()["text"] == "First paragraph.\n\nSecond paragraph."
    assert "score" not in r.json()


def test_preview_limits_response_but_keeps_full_length():
    c = TestClient(app)
    raw = ("A" * 5200).encode("utf-8")
    r = c.post("/api/preview", files={"file": ("long.txt", raw, "text/plain")})
    assert r.status_code == 200
    assert r.json()["char_count"] == 5200
    assert len(r.json()["text"]) == 5000
    assert r.json()["truncated"] is True


def test_preview_rejects_bad_upload():
    c = TestClient(app)
    r = c.post("/api/preview", files={"file": ("essay.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 400
    assert r.json()["error"] == "parse_failed"


def test_preview_language_hint_uses_text_after_display_limit():
    c = TestClient(app)
    raw = ("English text. " * 420 + "中文正文内容。" * 160).encode("utf-8")
    r = c.post("/api/preview", files={"file": ("mixed.txt", raw, "text/plain")})
    assert r.status_code == 200
    assert r.json()["truncated"] is True
    assert "中文" not in r.json()["text"]
    assert r.json()["language_hint"] == "bi"


def test_preview_unknown_language_is_explicit():
    c = TestClient(app)
    r = c.post("/api/preview", files={"file": ("numbers.txt", b"1234567890", "text/plain")})
    assert r.json()["language_hint"] is None


def test_inflating_docx_gets_a_clear_error_on_both_upload_paths(monkeypatch):
    """压缩后只有几 KB、解压后巨大的 docx：预览和检测都要在解析前拒绝，且错误文案可读。"""
    import zipfile
    from io import BytesIO

    from docx import Document

    from app import extract

    monkeypatch.setattr(extract, "MAX_DOCX_UNCOMPRESSED_BYTES", 100_000)
    doc = Document()
    doc.add_paragraph("Short body.")
    src = BytesIO()
    doc.save(src)
    out = BytesIO()
    with (
        zipfile.ZipFile(BytesIO(src.getvalue())) as zin,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        zout.writestr("word/media/padding.bin", b"\0" * 2_000_000)
    bomb = out.getvalue()
    assert len(bomb) < 100_000

    hub.loaded = {"zh": True, "en": True}
    hub.phase = "ready"
    c = TestClient(app)
    docx_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    for path, data in (("/api/preview", {}), ("/api/detect", {"lang": "en"})):
        r = c.post(path, data=data, files={"file": ("bomb.docx", bomb, docx_type)})
        assert r.status_code == 400, path
        assert r.json()["error"] == "archive_too_large", path
        assert "解压后太大" in r.json()["message"], path


def test_detect_json():
    c = TestClient(app)
    r = c.post("/api/detect", json={"lang": "en", "text": "word " * 80})
    assert r.status_code == 200
    body = r.json()
    assert "score" in body
    assert "error" not in body
    assert body["model_id"] == "ShantanuT01/vanguard-ai-text-detector"


def test_detect_too_short():
    c = TestClient(app)
    r = c.post("/api/detect", json={"lang": "en", "text": "short"})
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "too_short"
    assert "score" not in body


def test_english_ok_while_chinese_not_loaded():
    hub.loaded = {"zh": False, "en": True}
    c = TestClient(app)
    r = c.post("/api/detect", json={"lang": "en", "text": "word " * 80})
    assert r.status_code == 200


def test_chinese_not_ready():
    hub.loaded = {"zh": False, "en": True}
    c = TestClient(app)
    r = c.post("/api/detect", json={"lang": "zh", "text": "字" * 200})
    assert r.status_code == 503
    assert r.json()["error"] == "models_not_ready"


def test_bilingual_needs_both_models():
    hub.loaded = {"zh": False, "en": True}
    c = TestClient(app)
    r = c.post("/api/detect", json={"lang": "bi", "en": "word " * 40, "zh": "字" * 80})
    assert r.status_code == 503
    assert r.json()["error"] == "models_not_ready"


def test_bilingual_scores_each_side():
    hub.loaded = {"zh": True, "en": True}
    hub.score = lambda text, lang: 0.2 if lang == "en" else 0.7
    c = TestClient(app)
    r = c.post(
        "/api/detect",
        json={
            "lang": "bi",
            "en": "This abstract discusses climate policy and local evidence in plain detail. " * 4,
            "zh": "本文讨论气候政策与地方证据，篇幅足够单独打分。" * 4,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["lang"] == "bi"
    assert body["en"]["score"] == 0.2
    assert body["zh"]["score"] == 0.7


def test_sentence_scan_and_explain_do_not_need_a_full_essay():
    hub.loaded = {"zh": False, "en": True}
    hub.score = lambda text, lang: 0.91 if "AI" in text else 0.12
    c = TestClient(app)
    scanned = c.post(
        "/api/sentences",
        json={"lang": "en", "text": "AI wrote this whole sentence here. Humans vary the next one."},
    )
    assert scanned.status_code == 200
    assert scanned.json()["sentences"][0]["highlight"] == "high"
    explained = c.post(
        "/api/explain",
        json={"lang": "en", "text": "We delve into this pivotal issue today."},
    )
    assert explained.status_code == 200
    phrases = [row["phrase"] for row in explained.json()["markers"]]
    assert "delve into" in phrases
    assert "lengths" in explained.json()["rhythm"]


def test_paragraph_scope_accepts_a_single_block():
    hub.loaded = {"zh": False, "en": True}
    hub.score = lambda text, lang: 0.2
    c = TestClient(app)
    text = "Cats sat on the mat and looked around the room. " * 3
    rejected = c.post("/api/detect", json={"lang": "en", "text": text})
    assert rejected.status_code == 400
    assert rejected.json()["error"] == "too_short"
    accepted = c.post("/api/detect", json={"lang": "en", "text": text, "scope": "paragraph"})
    assert accepted.status_code == 200
    assert accepted.json()["paragraphs"][0]["score"] == 0.2


@pytest.mark.parametrize(
    ("lang", "text", "length", "segment_lengths"),
    [
        ("en", "red fish. " * 135, 270, [266]),
        ("zh", "甲" * 800 + "短结尾", 803, [800]),
    ],
)
def test_paragraph_recheck_reports_length_before_scoring_segmentation(
    monkeypatch,
    lang,
    text,
    length,
    segment_lengths,
):
    monkeypatch.setitem(hub.loaded, lang, True)
    r = TestClient(app).post("/api/detect", json={"lang": lang, "text": text, "scope": "paragraph"})
    assert r.status_code == 200
    result = r.json()
    assert result["document_length"] == length
    assert [p["source_length"] for p in result["paragraphs"]] == segment_lengths


def test_not_ready():
    hub.loaded = {"zh": False, "en": False}
    hub.phase = "downloading"
    c = TestClient(app)
    r = c.post("/api/detect", json={"lang": "en", "text": "word " * 80})
    assert r.status_code == 503
    assert r.json()["error"] == "models_not_ready"


def test_cancel_flag_stops_before_next_paragraph():
    import threading

    import pytest

    from app.errors import DetectError
    from app.main import cancellable

    calls = []
    cancel = threading.Event()

    def score(text, lang):
        calls.append(text)
        cancel.set()  # 模拟第一段跑完时客户端断开
        return 0.5

    wrapped = cancellable(score, cancel)
    wrapped("a", "en")
    with pytest.raises(DetectError) as ei:
        wrapped("b", "en")
    assert ei.value.code == "cancelled"
    assert calls == ["a"]


def test_bilingual_does_not_swallow_cancel():
    import pytest

    from app.bilingual import run_bilingual
    from app.errors import DetectError

    def score(text, lang):
        raise DetectError("cancelled")

    with pytest.raises(DetectError) as ei:
        run_bilingual(None, "word " * 40, "中文" * 60, None, None, score)
    assert ei.value.code == "cancelled"


def test_sentences_endpoint_takes_lower_of_single_and_context():
    c = TestClient(app)
    hub.score = lambda text, lang: 0.9 if "robot" in text else 0.1
    r = c.post(
        "/api/sentences",
        json={
            "lang": "en",
            "text": "A robot wrote this long line. A person wrote this other line.",
        },
    )
    assert r.status_code == 200
    rows = r.json()["sentences"]
    assert rows[0]["score"] == 0.9
    assert rows[1]["score"] == 0.1
