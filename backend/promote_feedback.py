"""Record a regression case from a privately reviewed feedback report."""
import argparse
import json
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.bilingual import BI_FLOOR
from app.errors import DetectError
from app.feedback import ExpectedLabel, FeedbackRequest, FeedbackText, Verdict
from app.loader import ModelHub
from app.pipeline import ScoredInput, run_detect

CASES_PATH = Path(__file__).with_name("tests") / "feedback_cases.json"


class RegressionCase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,79}$")
    text: FeedbackText
    document_length: int | None = Field(default=None, ge=1)
    lang: Literal["en", "zh"]
    scope: Literal["document", "bilingual_section"]
    genre: Literal["composition", "paper"] | None = None
    expected: ExpectedLabel
    reported_verdict: Verdict
    baseline_verdict: Verdict


def load_cases(path: Path = CASES_PATH) -> list[RegressionCase]:
    cases = [RegressionCase.model_validate(case) for case in json.loads(path.read_text(encoding="utf-8"))]
    if len({case.name for case in cases}) != len(cases):
        raise ValueError("feedback case names must be unique")
    return cases


def write_cases(path: Path, cases: list[RegressionCase]) -> None:
    pending = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            pending = Path(stream.name)
            json.dump([case.model_dump(exclude_none=True) for case in cases], stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(pending, path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def replay(hub: ModelHub, case: RegressionCase) -> Verdict:
    hub.assert_ready(case.lang)
    bilingual = case.scope == "bilingual_section"
    return run_detect(
        case.lang, case.text if isinstance(case.text, str) else None, None, None, hub.score,
        length_floor=BI_FLOOR[case.lang] if bilingual else None,
        model_revision=hub.revisions.get(case.lang), genre=case.genre,
        score_many=None if bilingual else hub.score_many,
        scored_input=ScoredInput(case.text, case.document_length) if isinstance(case.text, list) else None,
    )["verdict"]


def promote(report_path: Path, approved_text: Path, name: str, hub: ModelHub, path: Path = CASES_PATH) -> RegressionCase:
    cases = load_cases(path)
    if any(case.name == name for case in cases):
        raise ValueError("feedback case name already exists")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.pop("schema_version", None) != 1:
        raise ValueError("unsupported feedback schema")
    for field in ("id", "created_at"):
        report.pop(field, None)
    sample = FeedbackRequest.model_validate({**report, "consent": True})
    approved = approved_text.read_text(encoding="utf-8").strip()
    if isinstance(sample.text, list):
        segments = json.loads(approved)
        if not isinstance(segments, list) or len(segments) != len(sample.text):
            raise ValueError("approved text must preserve the ordered scoring segments")
        approved = segments
    case = RegressionCase(
        name=name, text=approved, document_length=sample.document_length, lang=sample.lang,
        scope=sample.scope, genre=sample.result.genre, expected=sample.expected,
        reported_verdict=sample.result.verdict, baseline_verdict=sample.result.verdict,
    )
    case = case.model_copy(update={"baseline_verdict": replay(hub, case)})
    write_cases(path, [*cases, case])
    return case


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--approved-text", required=True, type=Path,
                        help="Reviewed UTF-8 JSON array preserving scoring segments (plain text for legacy reports).")
    parser.add_argument("--name", required=True, help="Non-identifying slug for the case.")
    args = parser.parse_args()
    hub = ModelHub()
    hub._load_all()
    try:
        case = promote(args.report, args.approved_text, args.name, hub)
    except ValidationError:
        parser.exit(1, "Invalid feedback report or regression case. Nothing was promoted.\n")
    except DetectError as exc:
        parser.exit(1, f"Replay failed: {exc.code}. Nothing was promoted.\n")
    except (OSError, ValueError):
        parser.exit(1, "Could not read, validate or write the feedback case. Check paths, scoring segments and case name.\n")
    print(f"{case.name}: reported={case.reported_verdict}; replay={case.baseline_verdict}; expected={case.expected}")


if __name__ == "__main__":
    main()
