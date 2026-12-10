"""Collect licensed long human and AI documents for long-document threshold validation.

Every document exceeds the original whole-document limit (en > 8,000 words, zh > 10,000
non-whitespace characters) and stays within the 200,000-character long-document budget.
Selection uses fixed hashes, length and language only; it never reads detector scores.

Human sources: Wikipedia featured/good articles at their last revision before ChatGPT's
release (CC BY-SA 3.0), Project Gutenberg public-domain books (en), and long papers already
admitted by prepare_independent_benchmark.py (CC BY/BY-SA/CC0, after the pinned weights).
AI source: LongWriter-6k (Apache-2.0) long-form generations.
Outputs stay under the git-ignored experiments/benchmark-private/.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PRIVATE_ROOT = REPO_ROOT / "experiments" / "benchmark-private"
DEFAULT_OUT = PRIVATE_ROOT / "long-documents"
USER_AGENT = "EssayLongDocEval/1.0 (+https://github.com/Jul11us/essay-ai-detector/issues)"
POLICY_VERSION = "long-documents-v1"
SEED = "long-documents-20261206"
# Same limits as backend/app/length.py: documents must be beyond the old whole-document cap.
EN_MIN_WORDS = 8000
ZH_MIN_CHARS = 10000
MAX_CHARS = 200_000
WIKI_MIN_BYTES = {"en": 90_000, "zh": 45_000}
# Last revision before ChatGPT's public release, so Wikipedia text predates mass LLM editing.
WIKI_BEFORE = "2022-11-30T00:00:00Z"
WIKI_TEMPLATES = {
    "en": ["Template:Featured article"],
    "zh": ["Template:Featured article", "Template:Good article"],
}
LONGWRITER_URL = "https://huggingface.co/datasets/zai-org/LongWriter-6k/resolve/main/long.jsonl"
LONGWRITER_REVISION = "zai-org/LongWriter-6k@2024-08-14"
GUTENBERG_CATALOG = "https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz"
DELAYS = {"wikipedia.org": 1.0, "gutenberg.org": 2.0, "huggingface.co": 0.0}


def digest(value: str | bytes) -> str:
    return hashlib.sha256(value.encode("utf-8") if isinstance(value, str) else value).hexdigest()


def rank(key: str) -> str:
    return digest(f"{SEED}:{key}")


def split_for(group: str) -> str:
    return "calibration" if int(digest(f"{SEED}:split:{group}")[:8], 16) % 2 == 0 else "test"


def count_chars(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def zh_ratio(text: str) -> float:
    return len(re.findall(r"[\u3400-\u9fff]", text)) / max(1, count_chars(text))


def long_enough(text: str, lang: str) -> bool:
    if len(text) > MAX_CHARS:
        return False
    if lang == "zh":
        return count_chars(text) > ZH_MIN_CHARS and zh_ratio(text) >= 0.5
    return len(text.split()) > EN_MIN_WORDS and zh_ratio(text) < 0.01


class Fetcher:
    def __init__(self, raw: Path, offline: bool = False):
        self.raw, self.offline, self.last = raw, offline, {}
        raw.mkdir(parents=True, exist_ok=True)

    def get(self, url: str) -> bytes:
        path = self.raw / f"{digest(url)}.bin"
        if path.exists():
            return path.read_bytes()
        if self.offline:
            raise FileNotFoundError(f"Not cached: {url}")
        host = next((h for h in DELAYS if urllib.parse.urlsplit(url).netloc.endswith(h)), None)
        if host is None:
            raise ValueError(f"Host not allowed: {url}")
        wait = DELAYS[host] - (time.monotonic() - self.last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(request, timeout=180) as response:
                    body = response.read()
                break
            except urllib.error.HTTPError as exc:
                if exc.code < 500 or attempt == 3:
                    raise
            except (urllib.error.URLError, TimeoutError):
                if attempt == 3:
                    raise
            time.sleep(15 * (attempt + 1))
        self.last[host] = time.monotonic()
        path.write_bytes(body)
        return body


class Paragraphs(HTMLParser):
    """Body paragraphs of rendered Wikipedia HTML; drops references, tables, navboxes and math."""

    SKIP = {"sup", "table", "style", "script", "math", "figure"}
    VOID = {"br", "img", "hr", "meta", "link", "input", "wbr", "source", "col", "area", "base"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.in_p, self.buf, self.out = [], False, [], []

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        cls = (dict(attrs).get("class") or "").split()
        if (
            self.stack
            or tag in self.SKIP
            or {"mw-empty-elt", "noprint", "reflist", "navbox"} & set(cls)
        ):
            self.stack.append(tag)
        elif tag == "p":
            self.in_p, self.buf = True, []

    def handle_endtag(self, tag):
        if self.stack:
            if tag in self.stack:
                while self.stack.pop() != tag:
                    pass
        elif tag == "p" and self.in_p:
            text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
            if text:
                self.out.append(text)
            self.in_p = False

    def handle_data(self, data):
        if self.in_p and not self.stack:
            self.buf.append(data)


def wiki_api(fetcher: Fetcher, lang: str, **params) -> dict:
    query = urllib.parse.urlencode({"format": "json", "formatversion": 2, **params})
    return json.loads(fetcher.get(f"https://{lang}.wikipedia.org/w/api.php?{query}"))


def long_titles(fetcher: Fetcher, lang: str, titles: list[str]):
    """Skip pages whose current wikitext is too small to exceed the old limit (score-independent)."""
    for start in range(0, len(titles), 50):
        batch = titles[start : start + 50]
        pages = wiki_api(fetcher, lang, action="query", prop="info", titles="|".join(batch))[
            "query"
        ]["pages"]
        sizes = {p["title"]: p.get("length", 0) for p in pages}
        yield from (t for t in batch if sizes.get(t, 0) >= WIKI_MIN_BYTES[lang])


def wikipedia(fetcher: Fetcher, lang: str, limit: int, audit: list) -> list[dict]:
    titles: set[str] = set()
    for template in WIKI_TEMPLATES[lang]:
        cont = None
        while True:
            params = {
                "action": "query",
                "list": "embeddedin",
                "eititle": template,
                "einamespace": 0,
                "eilimit": 500,
            }
            if cont:
                params["eicontinue"] = cont
            data = wiki_api(fetcher, lang, **params)
            titles.update(p["title"] for p in data["query"]["embeddedin"])
            cont = data.get("continue", {}).get("eicontinue")
            if not cont:
                break
    rows = []
    for title in long_titles(fetcher, lang, sorted(titles, key=lambda t: rank(f"wiki:{lang}:{t}"))):
        if len(rows) >= limit:
            break
        pages = wiki_api(
            fetcher,
            lang,
            action="query",
            prop="revisions",
            titles=title,
            rvstart=WIKI_BEFORE,
            rvdir="older",
            rvlimit=1,
            rvprop="ids|timestamp",
        )["query"]["pages"]
        revs = pages[0].get("revisions") if pages else None
        if not revs:
            audit.append(
                {
                    "source": f"wikipedia-{lang}",
                    "title_sha256": digest(title),
                    "status": "rejected",
                    "reasons": ["no_revision_before_cutoff"],
                }
            )
            continue
        rev = revs[0]
        params = {"action": "parse", "oldid": rev["revid"], "prop": "text", "disableeditsection": 1}
        if lang == "zh":
            params["variant"] = "zh-cn"
        parsed = wiki_api(fetcher, lang, **params)
        if "parse" not in parsed:
            audit.append(
                {
                    "source": f"wikipedia-{lang}",
                    "title_sha256": digest(title),
                    "status": "rejected",
                    "reasons": ["parse_failed"],
                }
            )
            continue
        parser = Paragraphs()
        parser.feed(parsed["parse"]["text"])
        text = "\n\n".join(parser.out)
        if not long_enough(text, lang):
            audit.append(
                {
                    "source": f"wikipedia-{lang}",
                    "title_sha256": digest(title),
                    "status": "rejected",
                    "reasons": ["length_out_of_range"],
                }
            )
            continue
        rows.append(
            {
                "lang": lang,
                "label": "human",
                "text": text,
                "source": f"Wikipedia ({lang}) featured/good article",
                "source_url": f"https://{lang}.wikipedia.org/w/index.php?oldid={rev['revid']}",
                "license": "CC BY-SA 3.0",
                "domain": "encyclopedia",
                "group_id": f"wikipedia-{lang}:{rev['revid']}",
                "writer_group": "wikipedia_editors",
                "first_version_at": None,
                "published_at": rev["timestamp"],
                "training_overlap": "possible",
                "training_overlap_evidence": "Public Wikipedia revision; may be in either model's training data",
            }
        )
        audit.append(
            {"source": f"wikipedia-{lang}", "title_sha256": digest(title), "status": "accepted"}
        )
    return rows


def gutenberg(fetcher: Fetcher, limit: int, audit: list) -> list[dict]:
    catalog = csv.DictReader(
        io.StringIO(gzip.decompress(fetcher.get(GUTENBERG_CATALOG)).decode("utf-8"))
    )
    books = [
        r
        for r in catalog
        if r["Type"] == "Text"
        and r["Language"] == "en"
        and r["Authors"].strip()
        and "Anonymous" not in r["Authors"]
        and "Various" not in r["Authors"]
    ]
    rows, authors = [], set()
    for book in sorted(books, key=lambda r: rank(f"pg:{r['Text#']}")):
        if len(rows) >= limit:
            break
        author = book["Authors"].split(";")[0].strip()
        if author in authors:
            continue
        book_id = book["Text#"]
        try:
            raw = fetcher.get(
                f"https://www.gutenberg.org/cache/epub/{book_id}/pg{book_id}.txt"
            ).decode("utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            audit.append(
                {
                    "source": "gutenberg",
                    "id": book_id,
                    "status": "rejected",
                    "reasons": [f"fetch_failed: {type(exc).__name__}"],
                }
            )
            continue
        start = re.search(r"\*\*\* ?START OF (THE|THIS) PROJECT GUTENBERG[^\n]*\n", raw)
        end = re.search(r"\*\*\* ?END OF (THE|THIS) PROJECT GUTENBERG", raw)
        text = raw[start.end() : end.start()] if start and end else ""
        text = re.sub(r"\r\n?", "\n", text).strip()
        if not long_enough(text, "en"):
            audit.append(
                {
                    "source": "gutenberg",
                    "id": book_id,
                    "status": "rejected",
                    "reasons": ["length_out_of_range"],
                }
            )
            continue
        authors.add(author)
        rows.append(
            {
                "lang": "en",
                "label": "human",
                "text": text,
                "source": "Project Gutenberg",
                "source_url": f"https://www.gutenberg.org/ebooks/{book_id}",
                "license": "Public domain (US)",
                "domain": "book",
                "group_id": f"gutenberg-author:{digest(author)[:16]}",
                "writer_group": "published_authors",
                "first_version_at": None,
                "published_at": None,
                "training_overlap": "possible",
                "training_overlap_evidence": "Public-domain book; may be in either model's training data",
            }
        )
        audit.append({"source": "gutenberg", "id": book_id, "status": "accepted"})
    return rows


def independent(path: Path, audit: list) -> list[dict]:
    if not path.exists():
        audit.append(
            {"source": "independent", "status": "skipped", "reasons": ["manifest_missing"]}
        )
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        text = (path.parent / row["file"]).read_text(encoding="utf-8")
        if not long_enough(text, row["lang"]):
            continue
        keep = {
            k: row[k]
            for k in (
                "lang",
                "label",
                "source",
                "source_url",
                "license",
                "training_overlap",
                "training_overlap_evidence",
                "first_version_at",
                "published_at",
            )
            if k in row
        }
        rows.append(
            {
                **keep,
                "text": text,
                "domain": "paper",
                "group_id": f"independent:{row['id']}",
                "writer_group": "published_authors",
            }
        )
    audit.append({"source": "independent", "status": "accepted", "count": len(rows)})
    return rows


def longwriter(fetcher: Fetcher, limits: dict, audit: list) -> list[dict]:
    rows, seen, counts = [], set(), Counter()
    data = [
        json.loads(line)
        for line in fetcher.get(LONGWRITER_URL).decode("utf-8").split("\n")
        if line.strip()
    ]
    for item in sorted(data, key=lambda r: rank("lw:" + r["messages"][0]["content"])):
        prompt, text = item["messages"][0]["content"], item["messages"][-1]["content"].strip()
        lang = "zh" if zh_ratio(text) >= 0.5 else "en"
        if counts[lang] >= limits[lang] or not long_enough(text, lang) or digest(prompt) in seen:
            continue
        seen.add(digest(prompt))
        counts[lang] += 1
        rows.append(
            {
                "lang": lang,
                "label": "ai",
                "text": text,
                "source": "LongWriter-6k",
                "source_url": LONGWRITER_URL,
                "license": "Apache-2.0",
                "domain": "long_form_generation",
                "group_id": f"longwriter:{digest(prompt)[:16]}",
                "writer_group": "known_generation_model",
                "first_version_at": None,
                "published_at": None,
                "training_overlap": "possible",
                "training_overlap_evidence": "Public 2024 dataset; may be in either model's training data",
            }
        )
    audit.append({"source": "longwriter", "status": "accepted", "counts": dict(counts)})
    return rows


def write(out: Path, rows: list[dict], audit: list, args: dict) -> dict:
    (out / "samples").mkdir(parents=True, exist_ok=True)
    manifest, seen = [], set()
    for row in rows:
        text = row.pop("text")
        h = digest(re.sub(r"\s+", " ", text).strip())
        if h in seen:
            continue
        seen.add(h)
        sample_id = f"long-{row['lang']}-{row['label']}-{h[:12]}"
        (out / "samples" / f"{sample_id}.txt").write_text(text, encoding="utf-8")
        row = {k: v for k, v in row.items() if v is not None}
        manifest.append(
            {
                "id": sample_id,
                "file": f"samples/{sample_id}.txt",
                **row,
                "split": split_for(row["group_id"]),
                "dataset_revision": f"{POLICY_VERSION}:{h[:16]}",
            }
        )
    manifest.sort(key=lambda r: r["id"])
    body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in manifest)
    (out / "manifest.jsonl").write_text(body, encoding="utf-8")
    counts = Counter(f"{r['lang']}/{r['label']}/{r['source']}/{r['split']}" for r in manifest)
    summary = {
        "policy_version": POLICY_VERSION,
        "seed": SEED,
        "args": args,
        "counts": dict(sorted(counts.items())),
        "manifest_sha256": digest(body),
        "audit": audit,
    }
    (out / "preparation.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--independent", type=Path, default=PRIVATE_ROOT / "independent" / "manifest.jsonl"
    )
    parser.add_argument("--wiki-en", type=int, default=40)
    parser.add_argument("--wiki-zh", type=int, default=80)
    parser.add_argument("--gutenberg", type=int, default=40)
    parser.add_argument("--ai-en", type=int, default=80)
    parser.add_argument("--ai-zh", type=int, default=80)
    parser.add_argument(
        "--offline", action="store_true", help="Rebuild using cached responses only"
    )
    args = parser.parse_args()
    out = args.out.resolve()
    if PRIVATE_ROOT.resolve() not in out.parents:
        raise SystemExit("--out must stay under experiments/benchmark-private/")
    fetcher, audit = Fetcher(out / "raw", offline=args.offline), []
    rows = (
        independent(args.independent.resolve(), audit)
        + wikipedia(fetcher, "en", args.wiki_en, audit)
        + wikipedia(fetcher, "zh", args.wiki_zh, audit)
        + gutenberg(fetcher, args.gutenberg, audit)
        + longwriter(fetcher, {"en": args.ai_en, "zh": args.ai_zh}, audit)
    )
    summary = write(out, rows, audit, {k: str(v) for k, v in vars(args).items()})
    print(
        json.dumps(
            {"counts": summary["counts"], "manifest_sha256": summary["manifest_sha256"]},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
