#!/usr/bin/env python3
"""Urban Planning New Papers: 2-stage RSS collector and Gemini summarizer."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import feedparser
import requests
from bs4 import BeautifulSoup

KST = timezone(timedelta(hours=9))
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_PATH = ROOT_DIR / "docs" / "data.json"

TRACK_ORDER = ["Nature·Science", "도시계획", "GeoAI", "재난·홍수"]
TRACK_PRIORITY = {name: idx for idx, name in enumerate(TRACK_ORDER)}

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

FEEDS: list[dict[str, Any]] = [
    # Nature·Science (키워드 게이트 적용 — 2종)
    {
        "track": "Nature·Science",
        "journal": "Nature",
        "url": "https://www.nature.com/nature.rss",
        "keyword_gate": True,
    },
    {
        "track": "Nature·Science",
        "journal": "Science",
        "url": "https://www.science.org/action/showFeed?type=etoc&feed=rss&jc=science",
        "keyword_gate": True,
    },
    # 도시계획 (5종)
    {
        "track": "도시계획",
        "journal": "Nature Cities",
        "url": "https://www.nature.com/natcities.rss",
        "keyword_gate": False,
    },
    {
        "track": "도시계획",
        "journal": "Sustainable Cities and Society",
        "url": "https://rss.sciencedirect.com/publication/science/22106707",
        "keyword_gate": False,
    },
    {
        "track": "도시계획",
        "journal": "Landscape and Urban Planning",
        "url": "https://rss.sciencedirect.com/publication/science/01692046",
        "keyword_gate": False,
    },
    {
        "track": "도시계획",
        "journal": "Cities",
        "url": "https://rss.sciencedirect.com/publication/science/02642751",
        "keyword_gate": False,
    },
    {
        "track": "도시계획",
        "journal": "Urban Climate",
        "url": "https://rss.sciencedirect.com/publication/science/22120955",
        "keyword_gate": False,
    },
    # GeoAI (5종)
    {
        "track": "GeoAI",
        "journal": "Computers, Environment and Urban Systems",
        "url": "https://rss.sciencedirect.com/publication/science/01989715",
        "keyword_gate": False,
    },
    {
        "track": "GeoAI",
        "journal": "ISPRS Journal of Photogrammetry and Remote Sensing",
        "url": "https://rss.sciencedirect.com/publication/science/09242716",
        "keyword_gate": False,
    },
    {
        "track": "GeoAI",
        "journal": "International Journal of Geographical Information Science",
        "url": "https://www.tandfonline.com/feed/rss/tgis20",
        "keyword_gate": False,
    },
    {
        "track": "GeoAI",
        "journal": "ISPRS International Journal of Geo-Information",
        "url": "https://www.mdpi.com/rss/journal/ijgi",
        "keyword_gate": False,
    },
    {
        "track": "GeoAI",
        "journal": "Environment and Planning B",
        "url": "https://journals.sagepub.com/action/showFeed?ui=0&mi=ehikzz&ai=2b4&jc=epba&type=etoc&feed=rss",
        "keyword_gate": False,
    },
    # 재난·홍수 (4종)
    {
        "track": "재난·홍수",
        "journal": "International Journal of Disaster Risk Reduction",
        "url": "https://rss.sciencedirect.com/publication/science/22124209",
        "keyword_gate": False,
    },
    {
        "track": "재난·홍수",
        "journal": "Natural Hazards and Earth System Sciences",
        "url": "https://nhess.copernicus.org/xml/rss2_0.xml",
        "keyword_gate": False,
    },
    {
        "track": "재난·홍수",
        "journal": "Natural Hazards",
        "url": "https://link.springer.com/search.rss?facet-content-type=Article&facet-journal-id=11069&channel-name=Natural%20Hazards",
        "keyword_gate": False,
    },
    {
        "track": "재난·홍수",
        "journal": "Journal of Flood Risk Management",
        "url": "https://onlinelibrary.wiley.com/feed/1753318x/most-recent",
        "keyword_gate": False,
    },
]

EXCLUDE_PATTERNS = [
    "editorial",
    "erratum",
    "corrigendum",
    "book review",
    "preface",
    "news & views",
    "perspective",
    "books & arts",
    "author correction",
    "publisher correction",
]

GATE_KEYWORDS = [
    "urban",
    "city",
    "cities",
    "metropolitan",
    "land use",
    "infrastructure",
    "built environment",
    "geospatial",
    "spatial",
    "remote sensing",
    "satellite",
    "gis",
    "earth observation",
    "digital twin",
    "flood",
    "inundation",
    "pluvial",
    "disaster",
    "hazard",
    "resilience",
    "risk",
    "coastal",
    "storm surge",
    "climate adaptation",
    "extreme weather",
    "subsidence",
]

GATE_REGEX = re.compile(
    "|".join(
        r"\bgis\b" if kw == "gis" else rf"\b{re.escape(kw)}"
        for kw in GATE_KEYWORDS
    ),
    re.IGNORECASE,
)


def clean_html(raw_html: str) -> str:
    """Strip HTML tags and normalize whitespace."""
    if not raw_html:
        return ""
    text = BeautifulSoup(raw_html, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def is_excluded_title(title: str) -> bool:
    """Return True if title matches any non-research exclusion pattern."""
    lowered = title.lower()
    return any(pattern in lowered for pattern in EXCLUDE_PATTERNS)


def passes_keyword_gate(title: str, abstract: str) -> bool:
    """Check whether Nature/Science entry matches urban/GeoAI/disaster keywords."""
    combined = f"{title} {abstract}"
    return bool(GATE_REGEX.search(combined))


def extract_abstract(entry: Any) -> str:
    """Extract and clean the longest available summary/content from an RSS entry."""
    candidates: list[str] = []
    if getattr(entry, "summary", None):
        candidates.append(clean_html(entry.summary))
    if getattr(entry, "description", None):
        candidates.append(clean_html(entry.description))
    for content_item in getattr(entry, "content", []) or []:
        val = content_item.get("value") if isinstance(content_item, dict) else getattr(content_item, "value", "")
        if val:
            candidates.append(clean_html(val))
    return max(candidates, key=len, default="")


def extract_authors(entry: Any) -> str:
    """Format authors list, truncating to 'et al.' when more than 3 authors."""
    authors_list: list[str] = []
    raw_authors = getattr(entry, "authors", None)
    if raw_authors:
        for item in raw_authors:
            name = item.get("name", "").strip() if isinstance(item, dict) else getattr(item, "name", "").strip()
            if name:
                authors_list.append(name)
    elif getattr(entry, "author", None):
        raw = str(entry.author).strip()
        if raw:
            authors_list = [a.strip() for a in re.split(r"\s*,\s*|\s*;\s*", raw) if a.strip()]

    if not authors_list:
        return "저자 정보 없음"
    if len(authors_list) > 3:
        return ", ".join(authors_list[:3]) + " et al."
    return ", ".join(authors_list)


def extract_date(entry: Any, fallback_date: str) -> str:
    """Extract publication date as YYYY-MM-DD."""
    parsed_time = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if parsed_time:
        try:
            return f"{parsed_time.tm_year:04d}-{parsed_time.tm_mon:02d}-{parsed_time.tm_mday:02d}"
        except (TypeError, ValueError):
            pass
    return fallback_date


def load_existing_data() -> list[dict[str, Any]]:
    """Load existing papers from docs/data.json."""
    if not DATA_PATH.exists():
        return []
    try:
        with DATA_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def sort_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort records by week desc, track priority asc, journal asc, date desc."""
    return sorted(
        records,
        key=lambda r: (
            r.get("week", ""),
            -TRACK_PRIORITY.get(r.get("track", ""), 999),
        ),
        reverse=True,
    )


def sort_records_canonical(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort records: newest week first, then track priority, then journal name."""
    return sorted(
        records,
        key=lambda r: (
            -int(r.get("week", "0000-00-00").replace("-", "") or "0"),
            TRACK_PRIORITY.get(r.get("track", ""), 999),
            r.get("journal", "").lower(),
            r.get("id", ""),
        ),
    )


def save_checkpoint(records: list[dict[str, Any]]) -> None:
    """Sort and atomically write docs/data.json."""
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    sorted_data = sort_records_canonical(records)
    tmp_path = DATA_PATH.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(sorted_data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    tmp_path.replace(DATA_PATH)


def next_id_counter(existing_records: list[dict[str, Any]], kst_compact_date: str) -> int:
    """Return the next sequential integer ID suffix for today's KST date."""
    prefix = f"upnp-{kst_compact_date}-"
    max_num = 0
    for rec in existing_records:
        rec_id = str(rec.get("id", ""))
        if rec_id.startswith(prefix):
            try:
                num = int(rec_id[len(prefix):])
                if num > max_num:
                    max_num = num
            except ValueError:
                continue
    return max_num + 1


def collect_stage_one(
    seen_urls: set[str], kst_today: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Stage 1: Fetch all 16 RSS feeds, filter, and classify candidates."""
    candidates: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    batch_urls: set[str] = set()

    for feed_cfg in FEEDS:
        track = feed_cfg["track"]
        journal = feed_cfg["journal"]
        url = feed_cfg["url"]
        use_gate = feed_cfg["keyword_gate"]

        http_status: str = "-"
        raw_count = 0
        passed_count = 0
        abstract_count = 0
        note = ""

        try:
            resp = requests.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml, */*"},
                timeout=20,
            )
            http_status = str(resp.status_code)
            resp.raise_for_status()

            parsed = feedparser.parse(resp.content)
            entries = getattr(parsed, "entries", []) or []
            raw_count = len(entries)

            if getattr(parsed, "bozo", False) and raw_count == 0:
                note = f"XML parse error: {getattr(parsed, 'bozo_exception', 'unknown')}"

            for entry in entries:
                link = str(getattr(entry, "link", "") or "").strip()
                title = clean_html(str(getattr(entry, "title", "") or ""))
                if not link or not title:
                    continue
                if link in seen_urls or link in batch_urls:
                    continue
                if is_excluded_title(title):
                    continue

                abstract_text = extract_abstract(entry)
                if use_gate and not passes_keyword_gate(title, abstract_text):
                    continue

                has_abstract = len(abstract_text) >= 80
                passed_count += 1
                if has_abstract:
                    abstract_count += 1

                batch_urls.add(link)
                candidates.append(
                    {
                        "track": track,
                        "journal": journal,
                        "date": extract_date(entry, kst_today),
                        "title": title,
                        "authors": extract_authors(entry),
                        "abstract": abstract_text,
                        "hasAbstract": has_abstract,
                        "url": link,
                    }
                )
        except requests.RequestException as exc:
            if http_status == "-":
                http_status = "ERR"
            note = str(exc)[:60]

        diagnostics.append(
            {
                "track": track,
                "journal": journal,
                "status": http_status,
                "raw": raw_count,
                "passed": passed_count,
                "has_abstract": abstract_count,
                "note": note,
            }
        )

    return candidates, diagnostics


def print_diagnostics_table(diagnostics: list[dict[str, Any]]) -> None:
    """Print Stage 1 per-journal diagnostic summary table."""
    print("\n=== Stage 1 RSS 진단 결과 (16종 저널) ===")
    header = f"{'트랙':<14} | {'저널명':<54} | {'HTTP':<4} | {'원시':>4} | {'통과':>4} | {'초록':>4} | 비고"
    print(header)
    print("-" * len(header))
    for row in diagnostics:
        print(
            f"{row['track']:<14} | {row['journal'][:54]:<54} | {row['status']:<4} | "
            f"{row['raw']:>4} | {row['passed']:>4} | {row['has_abstract']:>4} | {row['note']}"
        )
    tot_raw = sum(r["raw"] for r in diagnostics)
    tot_pass = sum(r["passed"] for r in diagnostics)
    tot_abs = sum(r["has_abstract"] for r in diagnostics)
    print("-" * len(header))
    print(f"합계: 원시 {tot_raw}건 / 필터 통과 {tot_pass}건 / 초록 보유 {tot_abs}건\n")


def select_round_robin(candidates: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Select up to `limit` items evenly across the 4 tracks via round-robin."""
    if limit <= 0:
        return []
    if len(candidates) <= limit:
        return list(candidates)

    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in candidates:
        buckets[item["track"]].append(item)

    selected: list[dict[str, Any]] = []
    while len(selected) < limit:
        added_in_round = False
        for track in TRACK_ORDER:
            if buckets[track]:
                selected.append(buckets[track].pop(0))
                added_in_round = True
                if len(selected) >= limit:
                    break
        if not added_in_round:
            break
    return selected


def summarize_with_gemini(client: Any, model_name: str, title: str, abstract: str) -> str:
    """Summarize paper abstract into 3-4 concise Korean sentences."""
    prompt = (
        "다음 도시계획·공간정보·재난관리 분야 학술 논문의 제목과 초록을 읽고, "
        "서두나 인사말 없이 연구 목적, 활용 데이터 및 방법론, 핵심 실증 결과를 "
        "자연스러운 한국어 3~4문장으로 압축해 요약하라.\n\n"
        f"제목: {title}\n"
        f"초록: {abstract}"
    )
    response = client.models.generate_content(model=model_name, contents=prompt)
    text = getattr(response, "text", "") or ""
    return re.sub(r"\s+", " ", text).strip()


def run_stage_two(
    candidates: list[dict[str, Any]],
    existing_records: list[dict[str, Any]],
    limit: int,
    kst_today: str,
) -> None:
    """Stage 2: Save metadata-only papers and checkpoint-summarize abstract papers."""
    kst_compact = kst_today.replace("-", "")
    counter = next_id_counter(existing_records, kst_compact)
    records = list(existing_records)

    no_abs_items = [c for c in candidates if not c["hasAbstract"]]
    abs_items = [c for c in candidates if c["hasAbstract"]]

    # 1. Save papers without abstracts immediately (no LLM call)
    for item in no_abs_items:
        record = {
            "id": f"upnp-{kst_compact}-{counter:04d}",
            "week": kst_today,
            "track": item["track"],
            "journal": item["journal"],
            "date": item["date"],
            "title": item["title"],
            "authors": item["authors"],
            "summary": "",
            "hasAbstract": False,
            "url": item["url"],
        }
        counter += 1
        records.append(record)

    if no_abs_items:
        save_checkpoint(records)
        print(f"초록 미제공 논문 {len(no_abs_items)}건 메타데이터 저장 완료.")

    # 2. Round-robin selection and checkpoint summarization for papers with abstracts
    targets = select_round_robin(abs_items, limit)
    if not targets:
        print("LLM 요약 대상 신규 논문이 없습니다.")
        return

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print(
            "경고: GEMINI_API_KEY 환경변수가 설정되지 않아 요약을 건너뜁니다. "
            f"(대상 {len(targets)}건)",
            file=sys.stderr,
        )
        return

    from google import genai  # imported only when Stage 2 summarization runs

    model_name = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    client = genai.Client(api_key=api_key)

    print(f"총 {len(targets)}건 요약 시작 (모델: {model_name})...")
    for idx, item in enumerate(targets, start=1):
        try:
            summary_ko = summarize_with_gemini(client, model_name, item["title"], item["abstract"])
        except Exception as exc:
            print(f"[{idx}/{len(targets)}] 요약 실패 ({item['journal']}): {exc}", file=sys.stderr)
            if idx < len(targets):
                time.sleep(4.5)
            continue

        record = {
            "id": f"upnp-{kst_compact}-{counter:04d}",
            "week": kst_today,
            "track": item["track"],
            "journal": item["journal"],
            "date": item["date"],
            "title": item["title"],
            "authors": item["authors"],
            "summary": summary_ko,
            "hasAbstract": True,
            "url": item["url"],
        }
        counter += 1
        records.append(record)
        save_checkpoint(records)
        print(f"[{idx}/{len(targets)}] 체크포인트 저장 완료: {item['journal']} - {item['title'][:50]}")

        if idx < len(targets):
            time.sleep(4.5)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Urban Planning New Papers weekly collector")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run Stage 1 only and print per-journal diagnostics without calling Gemini or modifying data.json.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=40,
        help="Maximum number of papers to summarize with Gemini per run (default: 40).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    kst_today = datetime.now(KST).strftime("%Y-%m-%d")

    existing_records = load_existing_data()
    seen_urls = {str(rec.get("url", "")).strip() for rec in existing_records if rec.get("url")}

    candidates, diagnostics = collect_stage_one(seen_urls, kst_today)
    print_diagnostics_table(diagnostics)

    if args.dry_run:
        print("--dry-run 모드: Gemini API 호출 및 docs/data.json 수정을 생략하고 종료합니다.")
        return 0

    run_stage_two(candidates, existing_records, args.limit, kst_today)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
