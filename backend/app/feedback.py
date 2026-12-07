import hashlib
import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

Verdict = Literal["low", "uncertain", "high"]
ExpectedLabel = Literal["human", "ai", "uncertain"]
MAX_FEEDBACK_BYTES = 64 * 1024 * 1024
_save_lock = threading.Lock()


class FeedbackStoreFull(Exception):
    pass


def _nonblank(text: str) -> str:
    if not text.strip():
        raise ValueError("blank text")
    return text


def _bounded_segments(segments: list[str]) -> list[str]:
    if sum(map(len, segments)) > 400_000:
        raise ValueError("scored segments exceed the report text limit")
    return segments


FeedbackText = (
    Annotated[str, Field(min_length=1, max_length=400_000), AfterValidator(_nonblank)]
    | Annotated[list[Annotated[str, AfterValidator(_nonblank)]], Field(min_length=1, max_length=20_000),
                AfterValidator(_bounded_segments)]
)


class ReportedResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    verdict: Verdict
    score: float = Field(ge=0, le=1)
    confidence: Literal["low", "medium", "high"]
    model_id: str = Field(min_length=1, max_length=200)
    model_revision: str | None = Field(default=None, max_length=200)
    genre: Literal["composition", "paper"] | None = None
    adjustment: str | None = Field(default=None, max_length=100)


class FeedbackSample(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    text: FeedbackText
    document_length: int | None = Field(default=None, ge=1)
    lang: Literal["en", "zh"]
    scope: Literal["document", "bilingual_section"]
    expected: ExpectedLabel
    result: ReportedResult


class FeedbackRequest(FeedbackSample):
    consent: Literal[True]
    note: str = Field(default="", max_length=1000)
    app_version: str = Field(min_length=1, max_length=40)

    @field_validator("consent", mode="before")
    @classmethod
    def explicit_consent(cls, value: object) -> object:
        if value is not True:
            raise ValueError("explicit consent required")
        return value


def feedback_dir() -> Path:
    configured = os.environ.get("DETECTOR_FEEDBACK_DIR")
    return Path(configured).expanduser() if configured else Path.home() / ".essay-ai-detector" / "feedback"


def save_feedback(report: FeedbackRequest) -> bool:
    excluded = {"consent"} if report.document_length is not None else {"consent", "document_length"}
    data = report.model_dump(exclude=excluded)
    serialized = json.dumps(data, ensure_ascii=True, sort_keys=True, allow_nan=False)
    digest = hashlib.sha256(serialized.encode("ascii")).hexdigest()
    directory = feedback_dir()
    record = json.dumps({
        "schema_version": 1,
        "id": digest,
        "created_at": datetime.now(timezone.utc).isoformat(),
        **data,
    }, ensure_ascii=True, indent=2).encode("ascii")
    with _save_lock:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = directory / f"{digest}.json"
        if target.exists():
            return False
        total = len(record)
        if total > MAX_FEEDBACK_BYTES:
            raise FeedbackStoreFull
        for saved in directory.glob("*.json"):
            if saved.is_file():
                try:
                    total += saved.stat().st_size
                except FileNotFoundError:
                    continue
            if total > MAX_FEEDBACK_BYTES:
                raise FeedbackStoreFull
        return _write_report(directory, target, record)


def _write_report(directory: Path, target: Path, record: bytes) -> bool:
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
            pending = Path(stream.name)
            stream.write(record)
        try:
            os.link(pending, target)
        except FileExistsError:
            return False
    finally:
        if pending is not None:
            pending.unlink()
    return True
