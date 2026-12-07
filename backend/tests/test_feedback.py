import errno
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.pipeline import run_detect
from promote_feedback import load_cases, promote, replay


@pytest.fixture
def payload():
    return {
        "text": "一份合成测试作文。", "lang": "zh", "scope": "document",
        "result": {"verdict": "high", "score": 0.93, "confidence": "high",
                   "model_id": "test", "model_revision": "sha256:test"},
        "expected": "human", "note": "仅供自动测试", "app_version": "0.1.0", "consent": True,
    }


def test_saves_once_with_no_text_in_response(tmp_path, monkeypatch, payload):
    destination = tmp_path / "reports"
    monkeypatch.setenv("DETECTOR_FEEDBACK_DIR", str(destination))
    with TestClient(app) as client:
        first = client.post("/api/feedback", json=payload)
        assert first.status_code == 201
        assert first.json() == {"saved": True}
        assert first.headers["cache-control"] == "no-store"
        files = list(destination.iterdir())
        assert len(files) == 1
        record = json.loads(files[0].read_text(encoding="utf-8"))
        assert record["id"] == files[0].stem
        assert record["created_at"].endswith("+00:00")
        for key in payload.keys() - {"consent", "result"}:
            assert record[key] == payload[key]
        assert record["result"]["model_revision"] == "sha256:test"
        assert "consent" not in record
        second = client.post("/api/feedback", json=payload)
        assert second.status_code == 200
        assert second.json() == {"saved": False}
        assert list(destination.iterdir()) == files
        assert json.loads(files[0].read_text(encoding="utf-8")) == record


@pytest.mark.parametrize("changes", [
    {"consent": False}, {"consent": 1}, {"consent": "true"}, {"consent": None},
    {"expected": "unknown"}, {"text": "  "}, {"note": "a" * 1001},
    {"result": {"verdict": "high", "score": 900}},
])
def test_invalid_feedback_is_never_written(tmp_path, monkeypatch, payload, changes):
    monkeypatch.setenv("DETECTOR_FEEDBACK_DIR", str(tmp_path / "reports"))
    payload.update(changes)
    with TestClient(app) as client:
        response = client.post("/api/feedback", json=payload)
    assert response.status_code == 400
    assert not list(tmp_path.iterdir())
    if payload["text"].strip():
        assert payload["text"] not in response.text


def test_rejects_non_json_without_writing(tmp_path, monkeypatch, payload):
    monkeypatch.setenv("DETECTOR_FEEDBACK_DIR", str(tmp_path / "reports"))
    with TestClient(app) as client:
        response = client.post("/api/feedback", content=json.dumps(payload), headers={"content-type": "text/plain"})
    assert response.status_code == 400
    assert not list(tmp_path.iterdir())


def test_storage_error_does_not_expose_paths(tmp_path, monkeypatch, payload):
    destination = tmp_path / "not-a-directory"
    destination.touch()
    monkeypatch.setenv("DETECTOR_FEEDBACK_DIR", str(destination))
    with TestClient(app) as client:
        response = client.post("/api/feedback", json=payload)
    assert response.status_code == 503
    assert str(destination) not in response.text


def test_feedback_store_cap_preserves_saved_reports_and_accepts_retries(tmp_path, monkeypatch, payload):
    destination = tmp_path / "reports"
    monkeypatch.setenv("DETECTOR_FEEDBACK_DIR", str(destination))
    with TestClient(app) as client:
        assert client.post("/api/feedback", json=payload).status_code == 201
        (report,) = destination.iterdir()
        stored = report.read_bytes()
        monkeypatch.setattr("app.feedback.MAX_FEEDBACK_BYTES", len(stored))
        duplicate = client.post("/api/feedback", json=payload)
        assert duplicate.json() == {"saved": False}
        another = {**payload, "expected": "ai"}
        full = client.post("/api/feedback", json=another)
        assert full.status_code == 507
        assert full.json()["error"] == "feedback_store_full"
        assert list(destination.iterdir()) == [report]
        assert report.read_bytes() == stored
        report.unlink()
        assert client.post("/api/feedback", json=another).status_code == 201


def test_promotion_exports_only_approved_text_and_records_current_verdict(tmp_path, monkeypatch, payload):
    destination = tmp_path / "reports"
    monkeypatch.setenv("DETECTOR_FEEDBACK_DIR", str(destination))
    with TestClient(app) as client:
        assert client.post("/api/feedback", json=payload).status_code == 201
    (report,) = destination.iterdir()
    approved_text = tmp_path / "approved.txt"
    approved_text.write_text("已脱敏、另行获准公开的正文。", encoding="utf-8")
    fixtures = tmp_path / "cases.json"
    fixtures.write_text("[]", encoding="utf-8")

    def replay_approved_text(_hub, case):
        assert case.text == approved_text.read_text(encoding="utf-8")
        return "low"

    monkeypatch.setattr("promote_feedback.replay", replay_approved_text)
    case = promote(report, approved_text, "reviewed-sample", None, fixtures)
    assert case.expected == "human"
    assert case.reported_verdict == "high"
    assert case.baseline_verdict == "low"
    assert load_cases(fixtures) == [case]
    exported = fixtures.read_text(encoding="utf-8")
    assert payload["text"] not in exported
    assert payload["note"] not in exported
    with pytest.raises(ValueError, match="already exists"):
        promote(report, approved_text, "reviewed-sample", None, fixtures)
    assert fixtures.read_text(encoding="utf-8") == exported


def test_promotion_leaves_existing_fixtures_intact_on_partial_write(tmp_path, monkeypatch, payload):
    destination = tmp_path / "reports"
    monkeypatch.setenv("DETECTOR_FEEDBACK_DIR", str(destination))
    with TestClient(app) as client:
        assert client.post("/api/feedback", json=payload).status_code == 201
    (report,) = destination.iterdir()
    approved_text = tmp_path / "approved.txt"
    approved_text.write_text("approved example", encoding="utf-8")
    fixtures = tmp_path / "cases.json"
    original = b"[]\n"
    fixtures.write_bytes(original)
    monkeypatch.setattr("promote_feedback.replay", lambda _hub, _case: "low")

    def partial_write(_value, stream, **_kwargs):
        stream.write('[{"name":')
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("promote_feedback.json.dump", partial_write)
    with pytest.raises(OSError, match="No space left"):
        promote(report, approved_text, "reviewed-sample", None, fixtures)
    assert fixtures.read_bytes() == original
    assert set(tmp_path.iterdir()) == {destination, approved_text, fixtures}


def test_feedback_replay_preserves_a_scored_opening_line(tmp_path, monkeypatch, payload):
    opening = "This short opening line was actually scored"
    body = "I took the bus to the market and bought a small bag of apples for my sister to share after school. " * 14

    class FakeHub:
        revisions = {}
        score_many = None

        def __init__(self):
            self.parts = []

        def assert_ready(self, lang):
            assert lang == "en"

        def score(self, part, _lang):
            self.parts.append(part)
            return 0.91 if part == opening else 0.39

    hub = FakeHub()
    original = run_detect("en", opening + "\n" + body, None, None, hub.score)
    parts = [p["text"] for p in original["paragraphs"]]
    assert parts[0] == opening
    assert original["verdict"] == "uncertain"
    reconstructed = run_detect("en", "\n\n".join(parts), None, None, hub.score)
    assert reconstructed["verdict"] == "low"
    assert reconstructed["ignored"] == [{"text": opening, "reason": "标题或副标题"}]

    destination = tmp_path / "reports"
    monkeypatch.setenv("DETECTOR_FEEDBACK_DIR", str(destination))
    result = {key: original[key] for key in ("verdict", "score", "confidence", "model_id")}
    with TestClient(app) as client:
        response = client.post("/api/feedback", json={**payload, "lang": "en", "result": result,
                               "document_length": original["document_length"], "text": parts})
    assert response.status_code == 201
    (report,) = destination.iterdir()
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert saved["text"] == parts
    assert saved["document_length"] == original["document_length"]

    approved = tmp_path / "approved.json"
    fixtures = tmp_path / "cases.json"
    fixtures.write_text("[]", encoding="utf-8")
    approved.write_text(json.dumps(parts[1:]), encoding="utf-8")
    with pytest.raises(ValueError, match="must preserve"):
        promote(report, approved, "scored-opening", hub, fixtures)

    approved.write_text(json.dumps(parts), encoding="utf-8")
    case = promote(report, approved, "scored-opening", hub, fixtures)
    assert case.baseline_verdict == original["verdict"]
    assert hub.parts[-len(parts):] == parts
    assert replay(hub, load_cases(fixtures)[0]) == original["verdict"]
