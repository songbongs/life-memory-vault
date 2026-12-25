#!/usr/bin/env python3
"""Life Memory Vault MVP CLI.

This script is intentionally local-first and API-free. It captures raw records,
creates lightweight deterministic structure, searches the vault, and reports
tool readiness for the MacBook/Mac mini transition.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "memory-config.json"
EXAMPLE_CONFIG = ROOT / "memory-config.example.json"


FOLDER_LAYOUT = [
    "00_Inbox/Raw",
    "00_Inbox/Processed",
    "00_Inbox/Review",
    "10_Daily",
    "20_Records/Ledger",
    "20_Records/Health",
    "20_Records/Maintenance",
    "30_Actions/Tasks",
    "30_Actions/Appointments",
    "30_Actions/Reminders",
    "40_Notes/People",
    "40_Notes/Places",
    "40_Notes/Things",
    "40_Notes/Music",
    "40_Notes/Saves",
    "40_Notes/Experiences",
    "80_Assets/Originals/pdf",
    "80_Assets/Originals/images",
    "80_Assets/Originals/audio",
    "80_Assets/Originals/video",
    "80_Assets/Extracts/pdf",
    "80_Assets/Extracts/images",
    "80_Assets/Extracts/audio",
    "80_Assets/Extracts/video",
    "80_Assets/Thumbnails",
    "80_Assets/Keyframes",
    "90_System/Schemas",
    "90_System/Rules",
    "90_System/Templates",
    "90_System/Logs",
    "90_System/Prompts",
    "90_System/Index",
]


CHARTER = """# Memory Charter

This vault exists to remove friction from personal memory.

Mission:
- Capture fragmented memories from mobile, laptop, and AI environments with minimal effort.
- Preserve raw records without mutation.
- Let agents structure, link, lint, and retrieve the memories without adding burden to the user.
- Make memories easy to reuse from Obsidian, coding agents, and future MCP clients.

Operating principles:
- Capture first. Do not ask the user to classify at capture time.
- Raw is sacred. Never edit raw inbox notes; write processed markers or structured notes instead.
- Local and free first. Prefer local tools and subscription-based agent runs over metered APIs.
- Sensitive by default. Mark private memories clearly and avoid broad remote write access.
- Alert on friction. If the workflow becomes harder to use, report the friction and propose a simpler path.
"""


MEMORY_SCHEMA = """# Memory Schema

Raw note fields:
- id
- captured_at
- source
- raw_type
- status
- sensitivity
- source_url
- attachments
- hashtags (inline tags parsed from text: #private, #urgent, #task, etc.)

Structured note fields:
- memory_type
- source_raw
- confidence
- needs_review
- context
- sensitivity
- tags (list, for cross-search)
- related (list of [[wikilinks]] to related notes)
- updated_at (last modified by lint or repair)
- lint_method ("rule_based" or "ai")
- entity_refs (list of entity note paths referenced)

Common memory_type values:
- journal
- ledger
- task
- appointment
- purchase
- maintenance
- person
- group
- place
- thing
- situation
- trip
- food_drink
- artist
- song
- album
- playlist
- listening_log
- idea
- decision
"""


MUSIC_MOC = """# Music MOC

## Playlists

## Artists

## Songs

## Albums

## Listening Log

## Concerts
"""


LIFE_MEMORY_MOC = """# Life Memory MOC

전체 vault의 진입점이다. 카테고리별 MOC 링크와 주요 노트 목록을 유지한다.
AI lint가 새 노트를 추가할 때마다 이 문서의 관련 섹션을 업데이트한다.

## 카테고리별 인덱스

- [[90_System/Index/Music-MOC|Music Index]] — 음악, 플레이리스트
- [[90_System/Index/Maintenance-MOC|Maintenance Index]] — 차량, 가전, 집 유지보수/교체 기록
- [[90_System/Index/Ideas-MOC|Saves Index]] — GitHub·앱·서비스·아이디어 전체

## 최근 추가된 노트

<!-- AI lint가 새 노트 생성 시 이 섹션에 항목 추가 (최신순, 최대 20개 유지) -->

## 태그로 찾기

`#llmwiki` `#rag` `#agent` `#design` `#coding` `#plugin` `#webapp` `#invest` `#education`
`#song` `#playlist`
"""


MAINTENANCE_MOC = """# Maintenance MOC

차량, 가전, 집, 기기 등 유지보수 및 교체 기록 전체 진입점.

## 차량

<!-- 차량 관련 유지보수 노트 -->

## 가전/기기

<!-- 가전 및 전자기기 유지보수 노트 -->

## 집/시설

<!-- 집 관련 유지보수 노트 -->
"""


TOOL_POLICY = """# Local Tool Policy

Default order:
1. Lightweight local parsers: pdfplumber, pdftext, youtube-transcript-api, yt-dlp
2. Marker for complex PDF to Markdown conversion
3. PaddleOCR or PaddleOCR MCP for images, scans, receipts, and Korean OCR
4. Microsoft MarkItDown for broad office/document to Markdown conversion
5. OpenDataLoader PDF for reading order, tables, and bounding boxes
6. kordoc MCP for HWP/HWPX/HWPML and Korean public documents

Paid APIs are off by default. Subscription agent runs may be scheduled, but they still consume plan usage limits.
"""


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise SystemExit(f"Missing config: {path}. Copy memory-config.example.json to memory-config.json.")
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def vault_path(config: dict[str, Any]) -> Path:
    value = config.get("memoryVault", {}).get("vaultPath", "")
    if not value or value == "/path/to/your/memory/vault":
        raise SystemExit("memoryVault.vaultPath is not configured.")
    return Path(value).expanduser()


def rel(config: dict[str, Any], key: str, default: str) -> str:
    return config.get("memoryVault", {}).get(key, default)


def now_local() -> dt.datetime:
    return dt.datetime.now().astimezone()


def stamp() -> str:
    return now_local().strftime("%Y-%m-%d-%H%M%S")


def yaml_scalar(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def frontmatter(fields: dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in fields.items():
        if value is None or value == "":
            continue
        if isinstance(value, list) and not value:
            continue
        if isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        elif isinstance(value, (int, float)):
            lines.append(f"{key}: {value}")
        elif isinstance(value, list):
            lines.append(f"{key}:")
            for item in value:
                lines.append(f"  - {yaml_scalar(str(item))}")
        else:
            lines.append(f"{key}: {yaml_scalar(str(value))}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def parse_flow_list(raw: str) -> list[str] | None:
    """`["a", "b"]` 같은 한 줄 리스트를 실제 리스트로 바꾼다. 아니면 None.

    호출부는 **따옴표를 벗기기 전의 원본 값**을 넘겨야 한다. `source_raw: "[[노트]]"`
    처럼 따옴표에 싸인 값은 리스트가 아니라 스칼라이기 때문이다 — 따옴표를 먼저 벗기면
    위키링크가 리스트로 오인돼 볼트가 망가진다.
    """
    raw = raw.strip()
    if not (raw.startswith("[") and raw.endswith("]")):
        return None
    inner = raw[1:-1].strip()
    if not inner:
        return []
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = [item.strip().strip("\"'") for item in inner.split(",")]
    if not isinstance(parsed, list):
        return None
    return [str(item) for item in parsed]


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse YAML-ish frontmatter. Scalars stay strings; a `key:` with no value
    followed by `  - item` lines becomes a list (round-trips with frontmatter()).

    한 줄 리스트(`tags: ["a", "b"]`)도 리스트로 읽는다. 이게 없으면 문자열로 읽혀
    frontmatter() 가 `tags: "[\"a\", \"b\"]"` 로 되뱉고, 옵시디언이 태그를 통째로
    인식하지 못한다 (2026-08-30 수정. reclassify 로 이름만 바꿔도 매번 재발했다)."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end == -1:
        return {}, text
    raw = text[4:end].strip().splitlines()
    data: dict[str, Any] = {}
    list_key: str | None = None
    for line in raw:
        if list_key is not None and re.match(r"^\s+-\s+", line):
            data[list_key].append(re.sub(r"^\s+-\s+", "", line).strip().strip('"'))
            continue
        if ":" not in line or line.startswith((" ", "\t")):
            list_key = None
            continue
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        if value == "":
            # frontmatter() only emits an empty-value key as a (non-empty) list header
            data[key] = []
            list_key = key
        else:
            flow = parse_flow_list(value)          # 따옴표를 벗기기 **전**에 판정한다
            data[key] = value.strip('"') if flow is None else flow
            list_key = None
    return data, text[end + 4 :].lstrip()


def safe_name(text: str, fallback: str = "memory") -> str:
    text = re.sub(r"https?://", "", text)
    text = re.sub(r"[\\/:*?\"<>|#\[\]\n\r\t]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = text[:80].strip(" .")
    return text or fallback


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def atomic_write_text(path: Path, content: str) -> None:
    """Write text atomically: write to a temp file in the same directory, then os.replace.

    Prevents partial/corrupt files if the process is interrupted mid-write.
    The temp file lives in the same dir so os.replace stays on one filesystem.
    """
    ensure_parent(path)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def write_if_missing(path: Path, content: str) -> bool:
    if path.exists():
        return False
    atomic_write_text(path, content)
    return True


def relative_to_vault(path: Path, vault: Path) -> str:
    return path.relative_to(vault).as_posix()


def note_link(path: Path, vault: Path) -> str:
    rel_path = relative_to_vault(path, vault)
    if rel_path.endswith(".md"):
        rel_path = rel_path[:-3]
    return f"[[{rel_path}]]"


def init_vault(config: dict[str, Any]) -> None:
    vault = vault_path(config)
    created_dirs = 0
    for folder in FOLDER_LAYOUT:
        path = vault / folder
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created_dirs += 1

    files = {
        "90_System/Memory Charter.md": CHARTER,
        "90_System/Schemas/Memory Schema.md": MEMORY_SCHEMA,
        "90_System/Rules/Local Tool Policy.md": TOOL_POLICY,
        "90_System/Index/Music-MOC.md": MUSIC_MOC,
        "90_System/Index/Life-Memory-MOC.md": LIFE_MEMORY_MOC,
        "90_System/Index/Maintenance-MOC.md": MAINTENANCE_MOC,
        "90_System/Index/Ideas-MOC.md": "# Saves Index\n\n발견한 것들 전체 진입점 — GitHub·앱·서비스·아이디어.\n\n## #llmwiki\n\n## #rag\n\n## #agent\n\n## #design\n\n## #coding\n\n## #plugin\n\n## #webapp\n\n## #invest\n\n## #education\n",
        "90_System/Index/홈.md": "# 홈 인덱스\n\n볼트 전체 진입점. 뭔가를 찾을 때 여기서 시작.\n\n[[90_System/Index/Life-Memory-MOC|전체 메모리 맵]]\n[[90_System/Index/Ideas-MOC|Saves]]\n[[90_System/Index/Music-MOC|음악]]\n[[90_System/Index/Maintenance-MOC|정비]]\n",
    }
    created_files = 0
    for rel_path, content in files.items():
        if write_if_missing(vault / rel_path, content):
            created_files += 1

    print(json.dumps({"vault": str(vault), "created_dirs": created_dirs, "created_files": created_files}, ensure_ascii=False, indent=2))


def infer_raw_type(text: str, source_url: str | None, file_path: Path | None) -> str:
    target = " ".join([text, source_url or "", str(file_path or "")]).lower()
    if file_path:
        suffix = file_path.suffix.lower()
        if suffix in {".pdf"}:
            return "raw_pdf"
        if suffix in {".png", ".jpg", ".jpeg", ".heic", ".webp"}:
            return "raw_image"
        if suffix in {".mp3", ".m4a", ".wav", ".ogg", ".opus"}:
            return "raw_audio"
        if suffix in {".mp4", ".mov", ".mkv", ".webm"}:
            return "raw_video"
        return "raw_file"
    if "youtube.com" in target or "youtu.be" in target or "music.youtube.com" in target:
        return "raw_youtube"
    if source_url or re.search(r"https?://", target):
        return "raw_url"
    return "raw_text"


def copy_attachment(config: dict[str, Any], vault: Path, file_path: Path, raw_type: str) -> str:
    if not file_path.exists():
        raise SystemExit(f"Attachment not found: {file_path}")
    size = file_path.stat().st_size
    archive = config.get("archive", {})
    large_file = int(archive.get("largeFileBytes", 104857600))
    large_video = int(archive.get("largeVideoBytes", 52428800))
    is_video = raw_type == "raw_video"
    if size > (large_video if is_video else large_file):
        return f"external:{file_path}"

    assets = rel(config, "assetsFolder", "80_Assets")
    kind = {
        "raw_pdf": "pdf",
        "raw_image": "images",
        "raw_audio": "audio",
        "raw_video": "video",
    }.get(raw_type, "files")
    dest = vault / assets / "Originals" / kind / now_local().strftime("%Y/%m") / file_path.name
    ensure_parent(dest)
    if dest.exists():
        digest = hashlib.sha1(str(file_path).encode("utf-8")).hexdigest()[:8]
        dest = dest.with_name(f"{dest.stem}-{digest}{dest.suffix}")
    shutil.copy2(file_path, dest)
    return relative_to_vault(dest, vault)


HASHTAG_SENSITIVITY = {"private", "비공개", "민감"}
HASHTAG_TYPE_HINTS = {
    "task": "task", "할일": "task", "todo": "task",
    "maintenance": "maintenance", "교체": "maintenance", "정비": "maintenance",
    "purchase": "purchase", "구매": "purchase",
    "health": "health", "병원": "health", "약": "health",
    "food": "food_drink", "맛집": "food_drink", "카페": "food_drink",
    "idea": "idea", "아이디어": "idea",
    "trip": "trip", "여행": "trip",
    "music": "listening_log", "음악": "listening_log",
}


def parse_hashtags(text: str) -> tuple[list[str], str | None, str | None]:
    """Extract #hashtags from text. Returns (tags, sensitivity_override, type_hint)."""
    found = re.findall(r"#([\w가-힣]+)", text)
    tags = [t.lower() for t in found]
    sensitivity = "private" if any(t in HASHTAG_SENSITIVITY for t in tags) else None
    type_hint = next((HASHTAG_TYPE_HINTS[t] for t in tags if t in HASHTAG_TYPE_HINTS), None)
    return tags, sensitivity, type_hint


def save_raw(args: argparse.Namespace, config: dict[str, Any]) -> None:
    vault = vault_path(config)
    raw_folder = rel(config, "rawFolder", "00_Inbox/Raw")
    text = args.text or ""
    if not text and not sys.stdin.isatty():
        text = sys.stdin.read().strip()
    source_url = args.url
    file_path = Path(args.file).expanduser() if args.file else None
    raw_type = args.raw_type or infer_raw_type(text, source_url, file_path)
    attachments: list[str] = []
    if file_path:
        attachments.append(copy_attachment(config, vault, file_path, raw_type))

    hashtags, sensitivity_override, _type_hint = parse_hashtags(text)
    sensitivity = sensitivity_override or args.sensitivity

    captured = now_local().isoformat(timespec="seconds")
    if args.title or source_url or text:
        title_seed = args.title or source_url or (text.splitlines()[0] if text else "")
    else:
        title_seed = raw_type
    title = safe_name(str(title_seed), raw_type)
    path = vault / raw_folder / now_local().strftime("%Y/%m") / f"{stamp()}-{title}.md"
    record_id = hashlib.sha1(f"{captured}:{title}:{text}:{source_url}".encode("utf-8")).hexdigest()[:12]
    body = []
    if text:
        body.append(text)
    if source_url:
        body.append(f"Source URL: {source_url}")
    if attachments:
        body.append("Attachments:")
        body.extend(f"- [[{item}]]" if not item.startswith("external:") else f"- {item}" for item in attachments)

    content = frontmatter(
        {
            "id": record_id,
            "captured_at": captured,
            "source": args.source,
            "raw_type": raw_type,
            "status": "pending",
            "sensitivity": sensitivity,
            "source_url": source_url,
            "attachments": attachments,
            "hashtags": hashtags,
        }
    ) + "\n\n".join(body).strip() + "\n"
    atomic_write_text(path, content)
    print(json.dumps({"saved": relative_to_vault(path, vault), "id": record_id, "raw_type": raw_type, "hashtags": hashtags, "sensitivity": sensitivity}, ensure_ascii=False, indent=2))


MUSIC_URL_SIGNALS = ["music.youtube.com", "music.apple.com", "spotify.com", "soundcloud.com"]
MUSIC_SIGNALS = MUSIC_URL_SIGNALS + [
    "노래", "곡", "song", "artist", "아티스트", "앨범", "album",
    "playlist", "플레이리스트", "음악", "#music", "#음악",
]

FOLDER_BY_TYPE = {
    "task": "30_Actions/Tasks", "appointment": "30_Actions/Appointments",
    "reminder": "30_Actions/Reminders",
    "maintenance": "20_Records/Maintenance", "ledger": "20_Records/Ledger",
    "health": "20_Records/Health",
    "person": "40_Notes/People",
    "place": "40_Notes/Places", "thing": "40_Notes/Things",
    "song": "40_Notes/Music", "playlist": "40_Notes/Music",
    "food_drink": "40_Notes/Experiences", "trip": "40_Notes/Experiences",
    "save": "40_Notes/Saves",
    "project": "40_Notes/Saves", "product": "40_Notes/Saves",
    "idea": "40_Notes/Saves", "journal": "10_Daily",
}


def match_learned_rule(combined_lower: str, rules: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """Return the most specific active learned rule whose signal occurs in text, or None.

    rules: list of {signal(normalized lowercase), type, folder}. None/empty -> no match,
    so classify() with no rules behaves exactly as before (③d additive guarantee).
    """
    if not rules:
        return None
    for rule in sorted(rules, key=lambda r: len(r.get("signal", "")), reverse=True):
        signal = rule.get("signal", "")
        if signal and signal in combined_lower:
            return rule
    return None


def classify(text: str, meta: dict[str, str], rules: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    lower = text.lower()
    source_url = meta.get("source_url", "")
    combined = f"{lower} {source_url.lower()}"
    text_without_urls = re.sub(r"https?://\S+", " ", lower)
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    # "Artist - Title" 형태의 음악 메모 힌트. 그 자체로는 song을 확정하지 않고,
    # 아래 음악 분기에서 다른 음악 신호와 결합될 때만 song 확신을 높이는 데 쓴다.
    dash_pattern = bool(re.match(r"^\s*.+?\s+-\s+.+\s*$", first_line))
    has_music_signal = any(k in combined for k in MUSIC_SIGNALS)
    has_music_url = any(u in combined for u in MUSIC_URL_SIGNALS)
    # 명시적 "할 일" 신호. github 링크가 task를 product로 가로채지 않도록 가드로 쓴다.
    has_action = any(k in combined for k in ["할일", "todo", "to-do", "해야", "task"])

    result = {"memory_type": "journal", "folder": "10_Daily", "needs_review": False, "confidence": "medium"}
    # 학습된 규칙(③d) 선패스: 사용자 확인으로 승격된 signal이 매치되면 그 분류로 확정한다.
    # rules가 None/빈 리스트면 아래 키워드 분기로 흘러가 기존 동작과 100% 동일하다.
    matched = match_learned_rule(combined, rules)
    if matched is not None:
        folder = matched.get("folder") or FOLDER_BY_TYPE.get(matched["type"], result["folder"])
        result.update({"memory_type": matched["type"], "folder": folder, "confidence": "high", "needs_review": False})
    # 명시적 키워드를 음악보다 먼저 평가한다. 과거에는 " - " 패턴이 최우선이어서
    # "엄마 - 병원 예약" 같은 일반 메모가 song으로 오분류되고 가짜 엔티티가 생성됐다.
    elif not has_action and "github.com" in combined:
        # GitHub 리포·오픈소스 → save (40_Notes/Saves)
        result.update({"memory_type": "save", "folder": "40_Notes/Saves"})
    elif not has_action and (meta.get("raw_type") == "raw_url" and any(k in combined for k in ["서비스", "사용해볼", "써볼", "나중에", "tool", "app", "web service", "설치", "라이브러리", "오픈소스"])):
        # GitHub 아닌 웹 서비스·도구·북마크 → save (40_Notes/Saves)
        result.update({"memory_type": "save", "folder": "40_Notes/Saves"})
    elif any(k in text_without_urls for k in ["구매", "샀", "쇼핑", "장바구니", "shopping", "price"]) or re.search(r"\d[\d,]*\s*원", text_without_urls):
        result.update({"memory_type": "purchase", "folder": "30_Actions/Shopping"})
    elif any(k in combined for k in ["교체", "정비", "수리", "maintenance", "replace"]):
        result.update({"memory_type": "maintenance", "folder": "20_Records/Maintenance"})
    elif any(k in combined for k in ["버스 하차", "버스 픽업", "하원 버스", "등원 버스", "픽업 시간", "하원 시간", "리마인더"]) or \
         (any(k in combined for k in ["매주", "매일"]) and any(k in combined for k in ["버스", "픽업", "하원", "등원", "알림"])):
        result.update({"memory_type": "reminder", "folder": "30_Actions/Reminders"})
    elif any(k in combined for k in ["할일", "todo", "to-do", "해야", "task", "송금"]):
        result.update({"memory_type": "task", "folder": "30_Actions/Tasks"})
    elif any(k in combined for k in ["예약", "약속", "일정", "appointment", "meeting"]):
        result.update({"memory_type": "appointment", "folder": "30_Actions/Appointments"})
    elif any(k in combined for k in ["카페", "맛집", "식당", "restaurant", "cafe", "bakery"]):
        result.update({"memory_type": "food_drink", "folder": "40_Notes/Experiences"})
    elif any(k in combined for k in ["여행", "trip", "travel"]):
        result.update({"memory_type": "trip", "folder": "40_Notes/Experiences"})
    elif any(k in combined for k in ["아이디어", "idea"]):
        result.update({"memory_type": "save", "folder": "40_Notes/Saves"})
    elif has_music_signal:
        # 음악은 명시적 신호(음악 URL / 음악 키워드 / #음악 태그)가 있을 때만 분류한다.
        if "playlist" in combined or "플레이리스트" in combined:
            result.update({"memory_type": "playlist", "folder": "40_Notes/Music", "confidence": "medium"})
        else:
            # 음악 URL이나 "Artist - Title" 패턴이 동반되면 확신을 높이고,
            # 단순 음악 키워드만 있으면 low로 두어 AI lint가 재검토하게 한다.
            confidence = "medium" if (has_music_url or dash_pattern) else "low"
            result.update({"memory_type": "song", "folder": "40_Notes/Music", "confidence": confidence})
    if meta.get("raw_type") in {"raw_pdf", "raw_image", "raw_audio", "raw_video"}:
        result["needs_review"] = True
        result["confidence"] = "low"
    return result


def extract_artist_song(text: str) -> tuple[str | None, str | None]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    first = lines[0] if lines else text.strip()
    patterns = [
        r"^(.+?)\s+-\s+(.+)$",
        r"^(.+?)\s+--\s+(.+)$",
        r"^(.+?)\s+:\s+(.+)$",
    ]
    for pattern in patterns:
        match = re.match(pattern, first)
        if match:
            return safe_name(match.group(1), "artist"), safe_name(match.group(2), "song")
    return None, safe_name(first, "song") if first else None


def create_structured_note(vault: Path, folder: str, title: str, fields: dict[str, Any], body: str, on_conflict: str = "append") -> Path:
    """Write a structured note.

    on_conflict:
      "append"  - accumulate into the existing file (entity pages: artist/song).
      "unique"  - one file per distinct note. If a file with the same title already
                  exists but belongs to a *different* source_raw, write a hash-suffixed
                  file instead of merging two unrelated notes (title-collision fix).
                  Same source_raw -> overwrite in place (idempotent re-lint).
    """
    path = vault / folder / f"{safe_name(title)}.md"
    if on_conflict == "unique" and path.exists():
        existing = path.read_text(encoding="utf-8")
        source_raw = str(fields.get("source_raw", ""))
        if not (source_raw and source_raw in existing):
            digest = hashlib.sha1((source_raw or body).encode("utf-8")).hexdigest()[:6]
            path = path.with_name(f"{path.stem}-{digest}{path.suffix}")
        atomic_write_text(path, frontmatter(fields) + body.strip() + "\n")
        return path
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        if body not in existing:
            atomic_write_text(path, existing.rstrip() + "\n\n" + body + "\n")
    else:
        atomic_write_text(path, frontmatter(fields) + body.strip() + "\n")
    return path


def update_daily_index(vault: Path, date: "dt.date", note_rel: str, title: str, memory_type: str) -> None:
    """Append a link to today's date-index file in 10_Daily/.

    Creates the file with a header if it doesn't exist yet.
    Skips if the link is already present (idempotent).
    """
    daily_dir = vault / "10_Daily"
    daily_dir.mkdir(parents=True, exist_ok=True)
    daily_file = daily_dir / f"{date.strftime('%Y-%m-%d')}.md"

    link = f"- [[{note_rel}|{title}]]"

    if daily_file.exists():
        content = daily_file.read_text(encoding="utf-8")
        if note_rel in content:
            return  # already linked
        atomic_write_text(daily_file, content.rstrip() + "\n" + link + "\n")
    else:
        header = (
            f"---\ntype: daily-index\ndate: {date.strftime('%Y-%m-%d')}\n---\n\n"
            f"# {date.strftime('%Y-%m-%d')}\n\n"
        )
        atomic_write_text(daily_file, header + link + "\n")


def load_active_rules(args: argparse.Namespace, config: dict[str, Any]) -> list[dict[str, Any]]:
    """Load promoted learned rules (③d) to feed classify. Never fatal: any
    problem yields [] so lint behaves exactly as before learning existed."""
    if not config.get("learning", {}).get("enabled", True):
        return []
    try:
        import rules as rules_mod  # scripts/ is on sys.path when run as a script
        return rules_mod.from_config(args.config).active_rules()
    except Exception:
        return []


def content_hash(body: str) -> str:
    """Hash of the meaningful content (whitespace/case-normalized) for dedup."""
    return hashlib.sha1(" ".join(body.split()).lower().encode("utf-8")).hexdigest()[:16]


_REL_DAY = {"오늘": 0, "금일": 0, "내일": 1, "명일": 1, "모레": 2, "어제": -1, "엊그제": -2, "그저께": -2}
_REL_MONTH = {"지지난달": -2, "지난달": -1, "이번달": 0, "이달": 0, "다음달": 1, "담달": 1}
_REL_YEAR = {"재작년": -2, "작년": -1, "올해": 0, "금년": 0, "내년": 1, "명년": 1}


def _ymd2(year: int, month: int, day: int) -> str:
    return f"{year % 100:02d}.{month:02d}.{day:02d}"


def _shift_month(year: int, month: int, off: int) -> tuple[int, int]:
    idx = year * 12 + (month - 1) + off
    return idx // 12, idx % 12 + 1


def normalize_dates(text: str, ref: dt.date) -> list[str]:
    """Resolve dates mentioned in text to absolute YY.MM.DD, relative to capture date `ref`.

    - bare M/D or M월 D일 (no year) -> ref's year
    - bare D일 (no month) -> ref's year+month
    - relative words (오늘/내일/어제, 지난달/다음달 +D일, 작년/내년 +M월D일) -> resolved from ref
    Enriches records without mutating the raw. Best-effort; unknown forms are skipped.
    """
    out: set[str] = set()
    for word, off in _REL_DAY.items():
        if word in text:
            d = ref + dt.timedelta(days=off)
            out.add(_ymd2(d.year, d.month, d.day))
    for word, off in _REL_YEAR.items():
        for m, d in re.findall(re.escape(word) + r"\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일", text):
            m, d = int(m), int(d)
            if 1 <= m <= 12 and 1 <= d <= 31:
                out.add(_ymd2(ref.year + off, m, d))
    for word, off in _REL_MONTH.items():
        for d in re.findall(re.escape(word) + r"\s*(\d{1,2})\s*일", text):
            d = int(d)
            if 1 <= d <= 31:
                y, m = _shift_month(ref.year, ref.month, off)
                out.add(_ymd2(y, m, d))
    # Strip relative-prefixed forms so the absolute passes below don't re-count them
    # (e.g. "작년 3월 2일" must not also yield this year's 3월 2일).
    residual = re.sub(r"(?:재작년|작년|올해|금년|내년|명년)\s*\d{1,2}\s*월\s*\d{1,2}\s*일", "  ", text)
    residual = re.sub(r"(?:지지난달|지난달|이번달|이달|다음달|담달)\s*\d{1,2}\s*일", "  ", residual)
    for m, d in re.findall(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", residual):
        m, d = int(m), int(d)
        if 1 <= m <= 12 and 1 <= d <= 31:
            out.add(_ymd2(ref.year, m, d))
    for m, d in re.findall(r"(?<!\d)(\d{1,2})\s*/\s*(\d{1,2})(?!\d)", residual):
        m, d = int(m), int(d)
        if 1 <= m <= 12 and 1 <= d <= 31:
            out.add(_ymd2(ref.year, m, d))
    # day-only: further strip absolute M월D일 / M/D to avoid wrong-month duplicates
    day_only = re.sub(r"\d{1,2}\s*월\s*\d{1,2}\s*일", "  ", residual)
    day_only = re.sub(r"(?<!\d)\d{1,2}\s*/\s*\d{1,2}(?!\d)", "  ", day_only)
    for d in re.findall(r"(?<![\d/])(\d{1,2})\s*일(?!\s*(?:간|째|동안|치))", day_only):
        d = int(d)
        if 1 <= d <= 31:
            out.add(_ymd2(ref.year, ref.month, d))
    return sorted(out)


# ----------------------------------------------------------------- 여러 링크 메모 (묶음)
# 링크가 2개 이상인 저장글은 "묶음 노트 1개 + 링크마다 노트 1개"로 나눈다 (2026-11-24 사용자 결정 A).
# 링크별 노트는 자기 마커(`bundle_url`)를 가지므로 enrich·AI 요약·다듬기가 링크마다 따로 돈다.
BUNDLE_MIN_URLS = 2
BUNDLE_SECTION = "## 링크별 노트"
_BUNDLE_URL_RE = re.compile(r"https?://[^\s)\]>\"'`]+")
_BUNDLE_CHANNEL_RE = re.compile(r"https?://t\.me/[^/?#]+/?")  # 출처 채널 서명 (D-020)
_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*•·▪]\s*|\(?\d{1,3}(?:\s*[~\-–]\s*\d{1,3})?\s*[.)]\s*|\d{1,3}\s+)")
_LABEL_SPLIT_RE = re.compile(r"\s+(?:—|–|→|-|:)\s+|:\s+")


def _bundle_norm(url: str) -> str:
    import enrich  # 지연 import (enrich가 mem을 import한다)
    return unicodedata.normalize("NFC", enrich.normalize_url(url))


def _bundle_key(url: str) -> str:
    """'같은 링크인가' 비교용 열쇠. http/https·www.·끝의 /·GitHub 경로 대소문자를 같게 본다.

    마커 id(bundle_child_marker_id)는 예전 그대로 _bundle_norm을 쓴다 — 바꾸면 기존 링크별
    마커를 못 찾아 --force 재실행 때 노트가 또 생긴다 (2026-11-25 사용자 결정 A).
    """
    from urllib.parse import urlsplit, urlunsplit
    n = _bundle_norm(url)
    try:
        p = urlsplit(n)
    except ValueError:
        return n
    host = p.netloc.lower().removeprefix("www.")
    path = p.path.rstrip("/")
    if host == "github.com":
        path = path.lower()
    scheme = "https" if p.scheme in ("http", "https") else p.scheme
    return urlunsplit((scheme, host, path, p.query, ""))


def bundle_urls(body: str) -> list[str]:
    """요약할 진짜 링크만, 처음 나온 순서대로 중복 없이. t.me 채널 주소는 뺀다."""
    out: list[str] = []
    seen: set[str] = set()
    for u in _BUNDLE_URL_RE.findall(body or ""):
        u = u.rstrip(".,);:")
        if _BUNDLE_CHANNEL_RE.fullmatch(_bundle_norm(u)):
            continue
        key = _bundle_key(u)
        if key in seen:
            continue
        seen.add(key)
        out.append(u)
    return out


def _url_slug(url: str) -> str:
    from urllib.parse import urlsplit
    p = urlsplit(url)
    parts = [s for s in p.path.split("/") if s]
    host = p.netloc.lower().removeprefix("www.")
    if host == "github.com" and len(parts) >= 2:
        return parts[1]
    if parts:
        return parts[-1]
    return host.split(".")[0] if host else "link"


def _url_label(lines: list[str], url: str) -> str:
    """URL 바로 위(또는 같은 줄 앞)의 항목 이름 줄. 다른 URL 줄은 건너뛰고 빈 줄은 1개까지 넘는다."""
    for i, line in enumerate(lines):
        if url not in line:
            continue
        before = line.split(url)[0].strip(" :-–—→\t")
        if before and not _BUNDLE_URL_RE.search(before):
            return before
        blanks = 0
        for j in range(i - 1, -1, -1):
            prev = lines[j].strip()
            if not prev:
                blanks += 1
                if blanks > 1:
                    return ""
                continue
            if _BUNDLE_URL_RE.match(prev):
                continue
            return prev
        return ""
    return ""


def bundle_items(body: str) -> list[dict[str, str]]:
    """링크마다 {url, name, desc, title}. 이름이 없거나 여러 링크가 같은 이름이면 저장소 이름을 쓴다."""
    lines = (body or "").splitlines()
    items = []
    for url in bundle_urls(body):
        label = _LIST_PREFIX_RE.sub("", _url_label(lines, url)).strip()
        parts = _LABEL_SPLIT_RE.split(label, maxsplit=1)
        name = parts[0].strip() if label else ""
        desc = parts[1].strip() if len(parts) > 1 else ""
        if name and not desc and len(name) > 40:  # 문장형 줄 = 설명
            name, desc = "", name
        items.append({"url": url, "label": label, "name": name, "desc": desc})
    counts: dict[str, int] = {}
    for it in items:
        counts[it["name"]] = counts.get(it["name"], 0) + 1
    for it in items:
        slug = _url_slug(it["url"])
        if not it["name"]:
            it["name"] = slug
        elif counts[it["name"]] > 1:  # "7~8. Three.js Skills" 처럼 한 이름에 링크 여러 개
            it["desc"] = it["desc"] or it["name"]
            it["name"] = slug
        it["title"] = safe_name(f"{it['name']} — {it['desc']}" if it["desc"] else it["name"], slug)
    # 저장소 이름까지 같으면("12~13. MotionClone" 두 개) 만든 사람 이름을 붙여 노트가 겹치지 않게 한다
    titles: dict[str, int] = {}
    for it in items:
        titles[it["title"]] = titles.get(it["title"], 0) + 1
    for it in items:
        if titles[it["title"]] > 1:
            from urllib.parse import urlsplit
            parts = [s for s in urlsplit(it["url"]).path.split("/") if s]
            owner = parts[0] if parts else urlsplit(it["url"]).netloc
            name = f"{it['name']} ({owner})"
            it["title"] = safe_name(f"{name} — {it['desc']}" if it["desc"] else name, name)
    return items


def bundle_child_marker_id(raw_rel: str, url: str) -> str:
    return hashlib.sha1(f"{raw_rel}#{_bundle_norm(url)}".encode("utf-8")).hexdigest()[:16]


def existing_url_notes(processed_root: Path) -> dict[str, str]:
    """링크(_bundle_key) → 그 링크를 다루는 기존 노트. 묶음 노트·여러 도구 목록 메모는 뺀다.

    2026-11-25 (사용자 결정 A): 요약 상태와 상관없이 링크가 있는 노트는 다 '이미 있는 노트'로 본다
    (예: 요약 단계에서 `duplicate_url`로 표시된 노트도 그 링크의 노트다). 링크 2개짜리 옛 메모
    (extra_urls 1개)는 40_Notes/ 아래일 때만 첫 링크의 노트로 친다 — 대개 "도구 + 문서 링크"라서.
    링크 3개 이상 옛 메모는 여러 도구 목록이라 계속 뺀다. 링크별 노트·단일 링크 노트가 우선한다.
    """
    strong: dict[str, str] = {}
    weak: dict[str, str] = {}
    if not processed_root.exists():
        return strong
    for mk in sorted(processed_root.glob("*.json")):
        try:
            d = json.loads(mk.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        st = d.get("structured")
        if not st or d.get("duplicate_of") or d.get("merged_into") or d.get("bundle") or d.get("structured_deleted"):
            continue
        st = unicodedata.normalize("NFC", st)
        if d.get("bundle_url"):
            strong.setdefault(_bundle_key(d["bundle_url"]), st)
            continue
        e = d.get("enrichment") or {}
        url = e.get("url_normalized")
        if not url:
            continue
        extra = e.get("extra_urls") or []
        if not extra:
            strong.setdefault(_bundle_key(url), st)
        elif len(extra) == 1 and st.startswith("40_Notes/"):
            weak.setdefault(_bundle_key(url), st)
    return {**weak, **strong}


def _wikilink(rel_path: str, title: str) -> str:
    target = rel_path[:-3] if rel_path.endswith(".md") else rel_path
    return f"[[{target}|{title}]]"


def write_bundle_children(vault: Path, processed_root: Path, raw_rel: str, raw_link: str,
                          bundle_rel: str, items: list[dict[str, str]], base_fields: dict[str, Any],
                          url_notes: dict[str, str], captured_at: str, force: bool = False) -> list[dict[str, str]]:
    """링크별 노트·마커를 만들고 묶음 목록용 [{note, title, existing}]을 돌려준다.

    이미 그 링크만 다루는 노트가 있으면 새로 만들지 않고 그 노트를 가리키며, 그 노트에
    「다시 만남」 한 줄(D-021)을 단다. url_notes는 이번 실행에서 만든 노트로 갱신된다.
    """
    import enrich
    bundle_link = bundle_rel[:-3] if bundle_rel.endswith(".md") else bundle_rel
    out: list[dict[str, str]] = []
    for it in items:
        key = _bundle_key(it["url"])
        mk = processed_root / f"{bundle_child_marker_id(raw_rel, it['url'])}.json"
        prior = url_notes.get(key)
        if prior and not mk.exists():
            p = vault / prior
            if p.exists():
                text = p.read_text(encoding="utf-8")
                new = enrich.add_revisit(text, bundle_rel, captured_at)
                if new != text:
                    atomic_write_text(p, new)
            out.append({"note": prior, "title": Path(prior).stem, "existing": "1"})
            continue
        if mk.exists() and not force:
            try:
                d = json.loads(mk.read_text(encoding="utf-8"))
                if d.get("structured"):
                    out.append({"note": d["structured"], "title": Path(d["structured"]).stem, "existing": ""})
                    continue
            except (ValueError, OSError):
                pass
        fields = {**base_fields, "memory_type": "save", "confidence": "medium", "needs_review": False,
                  "bundle": f"[[{bundle_link}]]", "dates": []}
        lines = [f"# {it['title']}", "", "## Source", "", f"- {raw_link}", f"- 묶음: [[{bundle_link}]]",
                 "", "## Extracted note", "", it["name"], ""]
        if it["desc"]:
            lines += [it["desc"], ""]
        lines.append(it["url"])
        title = it["title"]
        # 묶음 노트와 제목이 같으면 source_raw도 같아서 묶음 노트를 덮어쓴다 (2026-12-25 발견)
        if unicodedata.normalize("NFC", f"40_Notes/Saves/{safe_name(title)}.md") == unicodedata.normalize("NFC", bundle_rel):
            title = safe_name(f"{title} ({_url_slug(it['url'])})", _url_slug(it["url"]))
            lines[0] = f"# {title}"
        path = create_structured_note(vault, "40_Notes/Saves", title, fields, "\n".join(lines) + "\n", on_conflict="unique")
        child_rel = relative_to_vault(path, vault)
        atomic_write_text(mk, json.dumps({
            "raw": raw_rel,
            "structured": child_rel,
            "bundle_parent": bundle_rel,
            "bundle_url": it["url"],
            "processed_at": now_local().isoformat(timespec="seconds"),
            "lint_method": "rule_based",
            "plan": {"memory_type": "save", "folder": "40_Notes/Saves", "needs_review": False, "confidence": "medium"},
            "entities_updated": [], "links_added": [], "mocs_updated": [],
        }, ensure_ascii=False, indent=2))
        url_notes[key] = child_rel
        out.append({"note": child_rel, "title": Path(child_rel).stem, "existing": ""})
    return out


# 나중에 '저장'이 된 메모 나누기 (2026-12-25 사용자 결정 "둘 다 해줘").
# 묶음 나누기는 rule lint가 처음 'save'로 분류할 때만 돌았다. 밤 AI 정리나 reclassify로 뒤늦게
# 'save'가 된 메모(예: 12/02 BGM 6곳, 처음엔 음악)는 링크가 여러 개여도 한 노트로 남았다.
# 자동 쓸기는 이 규칙이 생긴 11-24 이후 메모만 본다 — 그 전 옛 메모는 사용자가 하나씩 정한다(D-027).
BUNDLE_SWEEP_SINCE = "2026-11-24"


def _extracted_section(body: str) -> str:
    """노트의 `## Extracted note` 본문만 (요약 블록·`## 관련` 등은 뺀다 — 그 안의 링크는 원문 링크가 아니다)."""
    m = re.search(r"^## Extracted note\s*$", body, flags=re.M)
    if not m:
        return ""
    rest = body[m.end():]
    cut = [x.start() for x in (re.search(r"^## ", rest, flags=re.M), re.search(r"^<!-- enrich:begin", rest, flags=re.M)) if x]
    return rest[:min(cut)] if cut else rest


def split_saved_note(vault: Path, processed_root: Path, mk_path: Path, apply: bool,
                     url_notes: dict[str, str] | None = None,
                     titles: dict[str, str] | None = None) -> dict[str, Any] | None:
    """이미 정리된 'save' 노트 하나를 묶음 노트 + 링크별 노트로 나눈다. 나눌 게 없으면 None.

    11-25 소급 분리(D-027)와 같은 모양: 옛 노트가 묶음 노트가 되고(`## 링크별 노트` 추가,
    마커 bundle·bundle_children·bundle_backfilled_at), 옛 첫 링크 요약 블록은 그대로 둔다.
    titles: 링크 → 링크별 노트 제목 (미리보기에서 사람이 짧게 고친 것).
    """
    d = json.loads(mk_path.read_text(encoding="utf-8"))
    st = d.get("structured")
    # bundle_skip: 사람이 "나누지 않음"으로 정한 메모 (도구 1개 + 참고 링크 등, 2026-12-25)
    if (not st or d.get("bundle") or d.get("bundle_url") or d.get("bundle_skip") or d.get("duplicate_of")
            or d.get("merged_into") or d.get("structured_deleted")):
        return None
    note = vault / st
    if not note.exists():
        return None
    text = note.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)
    if meta.get("memory_type") != "save":
        return None
    items = bundle_items(_extracted_section(body))
    if len(items) < BUNDLE_MIN_URLS:
        return None
    for it in items:
        t = (titles or {}).get(it["url"])
        if t:
            it["title"] = safe_name(t, _url_slug(it["url"]))
    plan = {"note": st, "links": [{"url": it["url"], "title": it["title"]} for it in items]}
    if not apply:
        return plan
    if url_notes is None:
        url_notes = existing_url_notes(processed_root)
    # 이 노트 자신은 '그 링크의 기존 노트'가 아니다 (옛 2링크 메모는 첫 링크의 노트로 잡힌다)
    nst = unicodedata.normalize("NFC", st)
    for k in [k for k, v in url_notes.items() if v == nst]:
        del url_notes[k]  # 제자리에서 지운다 — 이번 실행에서 만든 링크별 노트가 다음 노트에도 보이게
    raw_rel = d.get("raw", "")
    source_raw = meta.get("source_raw", "")
    if isinstance(source_raw, list):
        source_raw = source_raw[0] if source_raw else ""
    raw_link = source_raw or f"[[{raw_rel[:-3] if raw_rel.endswith('.md') else raw_rel}]]"
    captured = ""
    raw_path = vault / raw_rel
    if raw_rel and raw_path.exists():
        captured = parse_frontmatter(raw_path.read_text(encoding="utf-8"))[0].get("captured_at", "")
    base_fields = {"memory_type": "save", "source_raw": raw_link, "confidence": "medium",
                   "needs_review": False, "sensitivity": meta.get("sensitivity", "normal"), "dates": []}
    children = write_bundle_children(vault, processed_root, raw_rel, raw_link, st, items, base_fields,
                                     url_notes, captured or d.get("processed_at", ""))
    listing = [BUNDLE_SECTION, ""] + [
        f"- {_wikilink(c['note'], c['title'])}" + (" (이미 있던 노트)" if c["existing"] else "")
        for c in children]
    text_now = note.read_text(encoding="utf-8")
    atomic_write_text(note, text_now.replace("\n## Extracted note\n", "\n" + "\n".join(listing) + "\n\n## Extracted note\n", 1))
    d["bundle"] = True
    d["bundle_children"] = [c["note"] for c in children]
    d["bundle_backfilled_at"] = now_local().isoformat(timespec="seconds")
    atomic_write_text(mk_path, json.dumps(d, ensure_ascii=False, indent=2))
    plan["children"] = [{"note": c["note"], "existing": bool(c["existing"])} for c in children]
    return plan


def keep_one_note(vault: Path, processed_root: Path, mk_path: Path, reason: str, apply: bool) -> dict[str, Any]:
    """주소가 여러 개여도 사실상 도구 하나인 메모를 한 노트로 둔다 (2026-12-26 사용자 결정 D-030).

    아직 안 나뉜 노트면 마커에 `bundle_skip`만 적는다. 이미 나뉘었으면 되돌린다: 이 묶음 때문에 새로
    생긴 링크별 노트·마커는 볼트 `.trash/bundle-keep-one-<날짜>/`로 옮기고(삭제 아님), 다른 노트가
    그 노트를 가리키던 링크는 원래 노트로 돌리거나(MOC 줄은 뺀다), 묶음 노트의 `## 링크별 노트` 절과
    묶음 표시를 지운다. 원래부터 있던 노트(「다시 만남」으로만 연결된 것)는 건드리지 않는다.
    """
    nfc = lambda s: unicodedata.normalize("NFC", s or "")  # noqa: E731
    d = json.loads(mk_path.read_text(encoding="utf-8"))
    st = d.get("structured", "")
    out: dict[str, Any] = {"note": st, "was_split": bool(d.get("bundle")), "moved_to_trash": [], "links_fixed": 0}
    kids: list[tuple[Path, dict[str, Any]]] = []
    if d.get("bundle"):
        for cand in processed_root.glob("*.json"):
            try:
                kd = json.loads(cand.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if kd.get("bundle_url") and nfc(kd.get("bundle_parent")) == nfc(st) and kd.get("raw") == d.get("raw"):
                kids.append((cand, kd))
    out["children"] = [kd.get("structured") for _, kd in kids]
    if not apply:
        return out
    trash = vault / ".trash" / f"bundle-keep-one-{now_local().strftime('%Y%m%d')}"
    parent_link = st[:-3] if st.endswith(".md") else st
    for cand, kd in kids:
        child = kd.get("structured", "")
        cpath = vault / child
        child_link = child[:-3] if child.endswith(".md") else child
        for md in vault.rglob("*.md"):
            if ".trash" in md.parts or nfc(relative_to_vault(md, vault)) in (nfc(child), nfc(st)):
                continue
            try:
                txt = md.read_text(encoding="utf-8")
            except OSError:
                continue
            if f"[[{child_link}" not in txt:
                continue
            if md.name.endswith("-MOC.md"):
                new = "\n".join(l for l in txt.split("\n") if f"[[{child_link}" not in l)
            else:
                new = re.sub(r"\[\[" + re.escape(child_link) + r"(\.md)?(\|[^\]]*)?\]\]", f"[[{parent_link}]]", txt)
            if new != txt:
                atomic_write_text(md, new)
                out["links_fixed"] += 1
        trash.mkdir(parents=True, exist_ok=True)
        if cpath.exists():
            shutil.move(str(cpath), str(trash / cpath.name))
        shutil.move(str(cand), str(trash / cand.name))
        out["moved_to_trash"].append(child)
    note = vault / st
    if note.exists():
        txt = note.read_text(encoding="utf-8")
        new = re.sub(r"\n" + re.escape(BUNDLE_SECTION) + r"\n.*?(?=\n## Extracted note\n)", "", txt, count=1, flags=re.S)
        if new != txt:
            atomic_write_text(note, new)
    for k in ("bundle", "bundle_children", "bundle_backfilled_at"):
        d.pop(k, None)
    if (d.get("enrichment") or {}).get("reason") == "bundle":
        d.pop("enrichment")  # 묶음이라 건너뛴 요약 → 이제 한 노트로서 첫 링크를 요약받게
    d["bundle_skip"] = reason
    atomic_write_text(mk_path, json.dumps(d, ensure_ascii=False, indent=2))
    return out


def bundle_split(args: argparse.Namespace, config: dict[str, Any]) -> None:
    """`bundle-split`: 노트 하나(--note) 또는 11-24 이후 메모 전체(기본)를 나눈다. 기본 미리보기.
    `--keep-one 이유`: 그 노트(--note 필수)를 나누지 않고 한 노트로 둔다 (이미 나뉘었으면 되돌림)."""
    nfc = lambda s: unicodedata.normalize("NFC", s or "")  # noqa: E731
    vault = vault_path(config)
    processed_root = vault / rel(config, "processedFolder", "00_Inbox/Processed")
    if getattr(args, "keep_one", ""):
        if not args.note:
            raise SystemExit("--keep-one은 --note와 함께 쓴다")
        mk = next((p for p in sorted(processed_root.glob("*.json"))
                   if nfc(json.loads(p.read_text(encoding="utf-8")).get("structured")) == nfc(args.note)
                   and not json.loads(p.read_text(encoding="utf-8")).get("bundle_url")), None)
        if mk is None:
            raise SystemExit(f"마커를 못 찾음: {args.note}")
        r = keep_one_note(vault, processed_root, mk, args.keep_one, args.apply)
        print(json.dumps({"dry_run": not args.apply, "keep_one": r}, ensure_ascii=False, indent=2))
        return
    titles = {}
    for t in args.title_for or []:
        url, _, title = t.partition("=")
        if title:
            titles[url.strip()] = title.strip()
    targets: list[Path] = []
    for mk in sorted(processed_root.glob("*.json")):
        try:
            d = json.loads(mk.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        st = nfc(d.get("structured"))
        if args.note:
            if st == nfc(args.note):
                targets.append(mk)
        elif st.startswith("40_Notes/Saves/") and str(d.get("processed_at", "")) >= args.since:
            targets.append(mk)
    url_notes = existing_url_notes(processed_root) if args.apply else None
    done = []
    for mk in targets:
        try:
            r = split_saved_note(vault, processed_root, mk, args.apply, url_notes, titles)
        except (ValueError, OSError) as exc:
            r = {"marker": mk.name, "error": str(exc)[:200]}
        if r:
            done.append(r)
    print(json.dumps({"dry_run": not args.apply, "checked": len(targets), "split": done},
                     ensure_ascii=False, indent=2))


def lint_vault(args: argparse.Namespace, config: dict[str, Any]) -> None:
    vault = vault_path(config)
    raw_root = vault / rel(config, "rawFolder", "00_Inbox/Raw")
    processed_root = vault / rel(config, "processedFolder", "00_Inbox/Processed")
    if not raw_root.exists():
        print(json.dumps({"processed": 0, "message": "raw folder missing"}, ensure_ascii=False, indent=2))
        return
    active_rules = load_active_rules(args, config)
    # content_hash -> {structured, raw}: first note per identical content (dedup).
    seen: dict[str, dict[str, str]] = {}
    if processed_root.exists():
        for mk in processed_root.glob("*.json"):
            try:
                d = json.loads(mk.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            ch, st = d.get("content_hash"), d.get("structured")
            if ch and st and not d.get("duplicate_of"):
                seen.setdefault(ch, {"structured": st, "raw": d.get("raw", "")})
    processed = 0
    duplicates = 0
    children_made = 0
    url_notes: dict[str, str] | None = None  # 묶음 메모가 처음 나올 때 한 번만 읽는다
    for raw_path in sorted(raw_root.rglob("*.md")):
        raw_rel = relative_to_vault(raw_path, vault)
        raw_id = hashlib.sha1(raw_rel.encode("utf-8")).hexdigest()[:16]
        marker = processed_root / f"{raw_id}.json"
        if marker.exists() and not args.force:
            continue
        text = raw_path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(text)

        # Dedup: identical content already structured by a *different* raw -> mark duplicate, skip note.
        chash = content_hash(body)
        prior = seen.get(chash)
        if prior and prior["raw"] != raw_rel:
            atomic_write_text(marker, json.dumps({
                "raw": raw_rel,
                "duplicate_of": prior["structured"],
                "content_hash": chash,
                "processed_at": now_local().isoformat(timespec="seconds"),
                "lint_method": "rule_based",
                "plan": {"memory_type": "duplicate", "folder": "", "confidence": "high", "needs_review": False},
            }, ensure_ascii=False, indent=2))
            duplicates += 1
            continue

        plan = classify(body, meta, active_rules)
        raw_link = note_link(raw_path, vault)
        ref_date = now_local().date()
        captured = meta.get("captured_at", "")
        if captured:
            try:
                ref_date = dt.datetime.fromisoformat(captured).date()
            except ValueError:
                pass
        base_fields = {
            "memory_type": plan["memory_type"],
            "source_raw": raw_link,
            "confidence": plan["confidence"],
            "needs_review": plan["needs_review"],
            "sensitivity": meta.get("sensitivity", "normal"),
            "dates": normalize_dates(body, ref_date),
        }
        title = safe_name(body.splitlines()[0] if body.splitlines() else raw_path.stem, plan["memory_type"])
        entities_updated: list[str] = []
        if plan["memory_type"] in {"song", "playlist"}:
            artist, song = extract_artist_song(body)
            if artist:
                ap = create_structured_note(vault, "40_Notes/People", artist, {"memory_type": "artist", "source_raw": raw_link}, f"# {artist}\n\n## Related raw\n\n- {raw_link}")
                entities_updated.append(relative_to_vault(ap, vault))
            if song:
                sp = create_structured_note(vault, "40_Notes/Music", song, {"memory_type": "song", "artist": artist or "", "source_raw": raw_link}, f"# {song}\n\n## Source\n\n- {raw_link}")
                entities_updated.append(relative_to_vault(sp, vault))
            title = title if plan["memory_type"] == "playlist" else song or title
        structured_body = f"# {title}\n\n## Source\n\n- {raw_link}\n\n## Extracted note\n\n{body.strip()}\n"
        items = bundle_items(body) if plan["memory_type"] == "save" else []
        is_bundle = len(items) >= BUNDLE_MIN_URLS
        note_path = create_structured_note(vault, str(plan["folder"]), title, base_fields, structured_body, on_conflict="unique")
        structured_rel = relative_to_vault(note_path, vault)
        bundle_children: list[dict[str, str]] = []
        if is_bundle:
            if url_notes is None:
                url_notes = existing_url_notes(processed_root)
            bundle_children = write_bundle_children(
                vault, processed_root, raw_rel, raw_link, structured_rel, items, base_fields,
                url_notes, captured, force=bool(args.force))
            listing = [BUNDLE_SECTION, ""] + [
                f"- {_wikilink(c['note'], c['title'])}" + (" (이미 있던 노트)" if c["existing"] else "")
                for c in bundle_children]
            text_now = note_path.read_text(encoding="utf-8")
            atomic_write_text(note_path, text_now.replace("\n## Extracted note\n", "\n" + "\n".join(listing) + "\n\n## Extracted note\n", 1))
            children_made += sum(1 for c in bundle_children if not c["existing"])
        seen.setdefault(chash, {"structured": structured_rel, "raw": raw_rel})
        # Daily index: link every new note from today's date file
        update_daily_index(vault, ref_date, structured_rel, title, plan["memory_type"])
        atomic_write_text(
            marker,
            json.dumps(
                {
                    "raw": raw_rel,
                    "structured": structured_rel,
                    "content_hash": chash,
                    "processed_at": now_local().isoformat(timespec="seconds"),
                    "lint_method": "rule_based",
                    "plan": plan,
                    "entities_updated": entities_updated,
                    "links_added": [],
                    "mocs_updated": [],
                    **({"bundle": True,
                        "bundle_children": [c["note"] for c in bundle_children],
                        # 묶음 노트 자체는 링크를 요약하지 않는다 — 링크별 노트가 한다
                        "enrichment": {"status": "skipped", "reason": "bundle",
                                       "enriched_at": now_local().isoformat(timespec="seconds")}}
                       if is_bundle else {}),
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        processed += 1
    print(json.dumps({"processed": processed, "duplicates": duplicates, "bundle_children": children_made}, ensure_ascii=False, indent=2))


def extract_search_tags(text: str) -> set[str]:
    """Tags for search: frontmatter `tags:` list values + inline #hashtags (lowercased)."""
    tags: set[str] = set()
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        fm = text[4:end] if end != -1 else ""
        in_tags = False
        for line in fm.splitlines():
            if re.match(r"^tags:\s*$", line):
                in_tags = True
                continue
            if in_tags:
                m = re.match(r'^\s+-\s*"?(.+?)"?\s*$', line)
                if m:
                    tags.add(m.group(1).lower())
                elif not line.startswith((" ", "\t")):
                    in_tags = False
    for h in re.findall(r"#([\w가-힣]+)", text):
        tags.add(h.lower())
    return tags


def make_snippet(text: str, lower: str, tokens: list[str]) -> str:
    idx = -1
    for token in tokens:
        i = lower.find(token)
        if i != -1:
            idx = i
            break
    idx = max(idx, 0)
    start = max(0, idx - 120)
    end = min(len(text), idx + 180)
    return re.sub(r"\s+", " ", text[start:end]).strip()


# 링크가 죽은 노트에 붙이는 태그. seek 이 기본으로 걸러낸다.
EXPIRED_TAG = "링크만료"


# 한글로 부르는 이름 → 노트에 적힌 영어 이름 (2026-11-02, 10문제 시험 ②: 「그록봇」 0건).
# 낱말 앞부분만 맞으면 된다(그록봇 → 그록 → grok). 새 이름은 여기에 한 줄씩 더한다.
NAME_ALIASES = {
    "그록": "grok", "뮤즈": "muse", "닷츠": "dots", "옵시디언": "obsidian", "클로드": "claude",
    "코덱스": "codex", "제미나이": "gemini", "깃허브": "github", "깃헙": "github", "노션": "notion",
}


# 목차(MOC)와 웹 원문 추출본은 낱말이 많아 위 자리를 차지한다(10문제 시험에서 위 5개 중 최대 4개).
# 메모 자체가 아니므로 검색에서 뺀다 — 노트가 추출본으로 링크해 둔다.
SEEK_SKIP = ("90_System/", "80_Assets/Extracts/")


def query_tokens(query: str) -> list[list[str]]:
    """낱말마다 [원래 낱말, 영어 이름…]. 문장부호에서 끊고(「비용(토큰)을」→ 비용·토큰·을),
    한 글자 낱말(내·을·등)은 거의 모든 노트에 있어 뺀다."""
    return [[t] + [en for ko, en in NAME_ALIASES.items() if t.startswith(ko)]
            for t in re.findall(r"\w+", query.lower()) if len(t) > 1]


def seek(args: argparse.Namespace, config: dict[str, Any]) -> None:
    vault = vault_path(config)
    groups = query_tokens(args.query)
    tokens = [t for g in groups for t in g]
    type_filter = (getattr(args, "type", "") or "").lower()
    tag_filter = (getattr(args, "tag", "") or "").lower()
    since = getattr(args, "since", "") or ""
    limit = args.limit
    # 링크가 죽어 더는 쓸 수 없는 노트는 기본적으로 검색에서 뺀다 (2026-08-30 추가).
    # 지우지는 않는다 — 기록으로 남기되 평소 검색 결과를 어지럽히지 않게 하는 것이 목적이다.
    # 일부러 찾고 싶으면 --include-expired 를 주거나 --tag 링크만료 로 콕 집어 찾는다.
    include_expired = bool(getattr(args, "include_expired", False)) or tag_filter == EXPIRED_TAG

    results = []
    for path in vault.rglob("*.md"):
        if any(part.startswith(".") for part in path.relative_to(vault).parts):
            continue
        if relative_to_vault(path, vault).startswith(SEEK_SKIP):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        meta, body = parse_frontmatter(text)
        memory_type = meta.get("memory_type", "").lower()
        note_tags = extract_search_tags(text)
        note_date = meta.get("updated_at") or meta.get("captured_at") or ""

        # filters
        if type_filter and memory_type != type_filter:
            continue
        if tag_filter and tag_filter not in note_tags:
            continue
        if not include_expired and EXPIRED_TAG in note_tags:
            continue
        if since and (not note_date or note_date[:len(since)] < since):
            continue

        lower = text.lower()
        # scoring: distinct tokens matched dominates; title/tag presence boosts.
        distinct = sum(1 for g in groups if any(t in lower for t in g))
        if groups and distinct == 0:
            continue
        title = f"{path.stem} {body.splitlines()[0] if body.splitlines() else ''}".lower()
        tags_joined = " ".join(note_tags)
        score = (distinct * 10 + sum(1 for g in groups if any(t in title for t in g)) * 5
                 + sum(1 for g in groups if any(t in tags_joined for t in g)) * 3)
        results.append({
            "path": relative_to_vault(path, vault),
            "score": score,
            "date": note_date,
            "memory_type": memory_type,
            "snippet": make_snippet(text, lower, tokens),
        })

    results.sort(key=lambda r: (r["score"], r["date"]), reverse=True)
    hits = results[:limit] if limit else results
    print(json.dumps({"query": args.query, "hits": hits, "total": len(results)}, ensure_ascii=False, indent=2))


_HOME_STATS_BEGIN = "<!-- stats:begin -->"
_HOME_STATS_END = "<!-- stats:end -->"


def home_update(config: dict[str, Any]) -> None:
    """Update the stats block in 90_System/홈.md with current digest numbers."""
    vault = vault_path(config)
    home = vault / "90_System" / "홈.md"
    if not home.exists():
        print(json.dumps({"skipped": "홈.md not found", "path": str(home)}, ensure_ascii=False, indent=2))
        return

    processed_root = vault / rel(config, "processedFolder", "00_Inbox/Processed")
    raw_root = vault / rel(config, "rawFolder", "00_Inbox/Raw")
    raw_count = len(list(raw_root.rglob("*.md"))) if raw_root.exists() else 0
    enr_total = enr_summarized = enr_failed = 0
    for mk in (processed_root.rglob("*.json") if processed_root.exists() else []):
        try:
            d = json.loads(mk.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        e = d.get("enrichment") or {}
        if e:
            enr_total += 1
            st = e.get("status", "")
            if st == "summarized":
                enr_summarized += 1
            elif st == "failed":
                enr_failed += 1

    date_str = now_local().strftime("%Y-%m-%d %H:%M")
    stats_line = f"**현황** ({date_str} 자동 갱신): 기록 {raw_count}건 · 링크 요약 {enr_summarized}/{enr_total}"
    if enr_failed:
        stats_line += f" · 실패 {enr_failed}건 ⚠️"
    stats_block = f"{_HOME_STATS_BEGIN}\n> {stats_line}\n{_HOME_STATS_END}"

    text = home.read_text(encoding="utf-8")
    if _HOME_STATS_BEGIN in text and _HOME_STATS_END in text:
        begin_idx = text.index(_HOME_STATS_BEGIN)
        end_idx = text.index(_HOME_STATS_END) + len(_HOME_STATS_END)
        new_text = text[:begin_idx] + stats_block + text[end_idx:]
    else:
        new_text = text.rstrip() + "\n\n" + stats_block + "\n"
    atomic_write_text(home, new_text)
    print(json.dumps({"updated": str(home), "stats": stats_line}, ensure_ascii=False, indent=2))


def digest(config: dict[str, Any]) -> None:
    vault = vault_path(config)
    raw_root = vault / rel(config, "rawFolder", "00_Inbox/Raw")
    processed_root = vault / rel(config, "processedFolder", "00_Inbox/Processed")
    raw_files = list(raw_root.rglob("*.md")) if raw_root.exists() else []
    raw_count = len(raw_files)
    processed_count = len(list(processed_root.rglob("*.json"))) if processed_root.exists() else 0
    # 미처리 = 마커가 없는 raw (lint_vault와 같은 판정). raw − 마커 수로 빼면 NFC/NFD 경로
    # 차이로 마커가 2개인 raw 때문에 실제보다 적게 나온다 (2026-10-08: 624 raw / 632 마커).
    pending_raw = sum(
        1 for p in raw_files
        if not (processed_root / f"{hashlib.sha1(relative_to_vault(p, vault).encode('utf-8')).hexdigest()[:16]}.json").exists()
    )
    by_type: dict[str, int] = {}
    # enrichment(트랙 A) 진행 통계: extracted=요약 대기, summarized=완료.
    enrichment = {"total": 0, "summarized": 0, "extracted": 0, "failed": 0, "skipped": 0, "duplicate_url": 0}
    structured_count = 0  # 중복 마커(duplicate_of) 제외 = 실제 구조화 노트 수
    duplicate_count = 0   # 같은 내용 재캡처로 기존 노트에 합쳐진 마커 수
    for marker in processed_root.rglob("*.json") if processed_root.exists() else []:
        try:
            data = json.loads(marker.read_text(encoding="utf-8"))
        except Exception:
            continue
        if data.get("duplicate_of"):  # 같은 내용 재캡처 마커 — 통계에서 제외
            duplicate_count += 1
            continue
        structured_count += 1
        memory_type = data.get("plan", {}).get("memory_type", "unknown")
        by_type[memory_type] = by_type.get(memory_type, 0) + 1
        enr = data.get("enrichment")
        if enr:
            enrichment["total"] += 1
            status = enr.get("status", "")
            if status in enrichment:
                enrichment[status] += 1
    print(json.dumps({"raw_notes": raw_count, "processed_markers": processed_count,
                      "pending_raw": pending_raw, "structured_notes": structured_count, "duplicate_markers": duplicate_count,
                      "by_type": by_type, "enrichment": enrichment}, ensure_ascii=False, indent=2))


def command_exists(command: str) -> bool:
    if not command:
        return False
    if "/" in command:
        return Path(command).expanduser().exists()
    return shutil.which(command) is not None


def python_module_exists(name: str) -> bool:
    code = f"import importlib.util as u; raise SystemExit(0 if u.find_spec({name!r}) else 1)"
    return subprocess.run([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def enrichment_dependency_status(checker=python_module_exists) -> dict[str, Any]:
    """trafilatura(URL enrich 기능 필수) 설치 여부 + 미설치 안내.

    checker 주입으로 테스트 가능. trafilatura가 없어도 doctor는 실패하지 않고,
    enrich 기능만 비활성된다(실제 enrich 명령은 A1에서 지연 import로 가드).
    """
    ok = checker("trafilatura")
    return {
        "trafilatura": ok,
        "hint": "" if ok else (
            "enrich 기능에 trafilatura가 필요합니다: "
            "python3 -m pip install --user --break-system-packages trafilatura"
        ),
    }


def doctor(config: dict[str, Any], config_path: Path) -> None:
    tools = config.get("tools", {})
    checks = {
        "yt-dlp": command_exists(tools.get("ytDlp", "yt-dlp")),
        "tesseract": command_exists(tools.get("tesseract", "tesseract")),
        "marker_single": command_exists(tools.get("markerSingle", "marker_single")),
        "paddleocr_file": command_exists(tools.get("paddleOcrFile", "paddleocr_file")),
        "paddleocr_mcp": command_exists(tools.get("paddleOcrMcp", "paddleocr_mcp")),
        "markitdown": command_exists(tools.get("markitdown", "markitdown")),
        "pdfplumber": python_module_exists("pdfplumber"),
        "pdftext": python_module_exists("pdftext"),
        "surya": python_module_exists("surya"),
        "youtube_transcript_api": python_module_exists("youtube_transcript_api"),
        "python_telegram_bot": python_module_exists("telegram"),
        "fastapi": python_module_exists("fastapi"),
        "mcp": python_module_exists("mcp"),
        "monolith": command_exists("monolith"),
    }
    queue_info: dict[str, Any] = {}
    try:
        _JOBS = ROOT / "scripts" / "jobs.py"
        jr = subprocess.run(
            [sys.executable, str(_JOBS), "list", "--status", "pending"],
            cwd=str(ROOT), text=True, capture_output=True,
        )
        if jr.returncode == 0:
            jdata = json.loads(jr.stdout or "{}")
            pending_jobs = jdata.get("jobs", [])
            by_type: dict[str, int] = {}
            for j in pending_jobs:
                t = j.get("type", "?")
                by_type[t] = by_type.get(t, 0) + 1
            oldest = min((j.get("created_at", "") for j in pending_jobs), default="")
            queue_info = {"pending_total": len(pending_jobs), "by_type": by_type, "oldest": oldest}
        else:
            queue_info = {"error": f"jobs exit {jr.returncode}"}
    except Exception as exc:  # noqa: BLE001
        queue_info = {"error": str(exc)[:100]}

    result = {
        "config": str(config_path),
        "vault": str(vault_path(config)),
        "checks": checks,
        "enrichment": enrichment_dependency_status(),
        "queue": queue_info,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def review_list(config: dict[str, Any]) -> None:
    vault = vault_path(config)
    review_root = vault / rel(config, "reviewFolder", "00_Inbox/Review")
    items = []
    if review_root.exists():
        for path in sorted(review_root.glob("*.md")):
            meta, _ = parse_frontmatter(path.read_text(encoding="utf-8", errors="ignore"))
            items.append({
                "file": path.name,
                "review_type": meta.get("review_type", ""),
                "reason": meta.get("reason", ""),
                "suggested_folder": meta.get("suggested_folder", ""),
            })
    print(json.dumps({"review": items, "count": len(items)}, ensure_ascii=False, indent=2))


def review_resolve(args: argparse.Namespace, config: dict[str, Any], config_path: Path) -> None:
    """Resolve a Review note into a structured note, record the decision (③d), delete the Review file.

    Raw notes are never touched. The decision is captured only when --signal is given.
    """
    vault = vault_path(config)
    review_root = vault / rel(config, "reviewFolder", "00_Inbox/Review")
    review_path = Path(args.file).expanduser()
    if not review_path.is_absolute():
        review_path = review_root / args.file
    if not review_path.exists():
        raise SystemExit(f"Review file not found: {review_path}")

    meta, body = parse_frontmatter(review_path.read_text(encoding="utf-8"))
    memory_type = args.type
    folder = args.folder or meta.get("suggested_folder") or FOLDER_BY_TYPE.get(memory_type, "10_Daily")
    source_raw = meta.get("source_raw", "")
    title = args.title or safe_name(body.splitlines()[0] if body.splitlines() else review_path.stem, memory_type)

    ref_date = now_local().date()
    captured = meta.get("captured_at", "")
    if captured:
        try:
            ref_date = dt.datetime.fromisoformat(captured).date()
        except ValueError:
            pass
    base_fields = {
        "memory_type": memory_type,
        "source_raw": source_raw,
        "confidence": "high",
        "needs_review": False,
        "sensitivity": meta.get("sensitivity", "normal"),
        "lint_method": "user_resolved",
        "updated_at": now_local().isoformat(timespec="seconds"),
        "dates": normalize_dates(body, ref_date),
    }
    structured_body = f"# {title}\n\n## 출처\n\n- {source_raw}\n\n## 내용\n\n{body.strip()}\n"
    note_path = create_structured_note(vault, folder, title, base_fields, structured_body, on_conflict="unique")

    decision = {"recorded": False}
    if args.signal:
        try:
            import rules as rules_mod
            store = rules_mod.from_config(config_path)
            store.add_decision(args.signal, memory_type, folder, source_raw, by="cli")
            decision = {"recorded": True, "signal": rules_mod.normalize_signal(args.signal)}
        except Exception as exc:
            decision = {"recorded": False, "error": str(exc)[:200]}

    review_path.unlink()
    print(json.dumps({
        "resolved": relative_to_vault(note_path, vault),
        "memory_type": memory_type,
        "review_deleted": review_path.name,
        "decision": decision,
    }, ensure_ascii=False, indent=2))


MUSIC_TYPES = {"song", "playlist", "artist", "album", "listening_log"}
MUSIC_PREFIXES = ("40_Notes/Music",)
CLASSIFIED_TOPS = {"10_Daily", "20_Records", "30_Actions", "40_Notes"}


def _link_to_relpath(link: str) -> str:
    """'[[00_Inbox/Raw/...]]' -> '00_Inbox/Raw/....md' (relative path string)."""
    m = re.search(r"\[\[(.+?)\]\]", link or "")
    if not m:
        return ""
    rel_path = m.group(1)
    return rel_path if rel_path.endswith(".md") else rel_path + ".md"


def prune_orphans(args: argparse.Namespace, config: dict[str, Any]) -> None:
    """Find (and with --apply, remove) orphan/ghost structured notes.

    Repeatable & idempotent — re-run to clean files that Google Drive restored.
    Detection is source_raw-based so legit-but-unreferenced music entities survive:
      (a) music-entity folder + its source raw classifies non-music (or raw gone) -> orphan
      (b) other folder + its source raw's current marker points to a DIFFERENT note -> ghost duplicate
      (c) otherwise unreferenced -> report only (could be a hand-made note)
    """
    vault = vault_path(config)
    processed_root = vault / rel(config, "processedFolder", "00_Inbox/Processed")
    # macOS stores filenames NFD while marker JSON holds NFC; normalize to NFC for
    # all path-string comparisons, otherwise referenced notes look "unreferenced".
    nfc = lambda s: unicodedata.normalize("NFC", s or "")
    referenced: set[str] = set()
    raw_to_structured: dict[str, str] = {}
    if processed_root.exists():
        for mk in processed_root.glob("*.json"):
            try:
                d = json.loads(mk.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            structured = d.get("structured")
            if structured:
                referenced.add(nfc(structured))
            for ent in d.get("entities_updated", []) or []:
                referenced.add(nfc(ent))
            if structured and not d.get("duplicate_of"):
                raw_to_structured[nfc(d.get("raw", ""))] = nfc(structured)

    orphans: list[dict[str, str]] = []
    report_only: list[str] = []
    for note in sorted(vault.rglob("*.md")):
        relp = relative_to_vault(note, vault)
        relp_n = nfc(relp)
        if relp_n.split("/")[0] not in CLASSIFIED_TOPS or relp_n in referenced:
            continue
        meta, _ = parse_frontmatter(note.read_text(encoding="utf-8", errors="ignore"))
        src = nfc(_link_to_relpath(meta.get("source_raw", "")))
        if relp_n.startswith(MUSIC_PREFIXES):
            raw = vault / src if src else None
            if not src or not raw.exists():
                orphans.append({"path": relp, "reason": "music_orphan(source raw 없음)"})
            else:
                _, raw_body = parse_frontmatter(raw.read_text(encoding="utf-8", errors="ignore"))
                mt = classify(raw_body, {})["memory_type"]
                if mt not in MUSIC_TYPES:
                    orphans.append({"path": relp, "reason": f"music_orphan(원본 현재분류={mt})"})
        else:
            current = raw_to_structured.get(src)
            # A marker can claim a "canonical" target that was itself since deleted or
            # renamed without the marker being updated. Deleting on a stale claim like
            # that would remove the only surviving copy, so verify the target actually
            # exists before treating this note as a deletable ghost duplicate.
            if src and current and current != relp_n and (vault / current).exists():
                orphans.append({"path": relp, "reason": f"ghost_duplicate(정식본={current})"})
            elif src and current and current != relp_n:
                report_only.append(f"{relp} (stale_marker: 정식본이라던 {current} 이(가) 존재하지 않음 — 삭제 보류)")
            else:
                report_only.append(relp)

    if not args.apply:
        print(json.dumps({"would_delete": len(orphans), "orphans": orphans, "report_only": report_only}, ensure_ascii=False, indent=2))
        return

    import tempfile
    backup = Path(tempfile.mkdtemp(prefix="lmv-prune-orphans-"))
    deleted: list[str] = []
    for o in orphans:
        p = vault / o["path"]
        if p.exists():
            shutil.copy2(p, backup / p.name)
            p.unlink()
            deleted.append(o["path"])
    print(json.dumps({"deleted": len(deleted), "backup": str(backup), "paths": deleted, "report_only": report_only}, ensure_ascii=False, indent=2))


def dedup_markers(args: argparse.Namespace, config: dict[str, Any]) -> None:
    """Clean up duplicate markers in two stages (dry-run default; --apply writes).

    1. Same raw (NFC/NFD filename dupes = one memo processed twice) -> keep one
       (prefer a structured marker, else oldest), delete the rest with backup.
    2. Same structured note from different raws (re-captured content) -> keep the
       oldest as canonical, convert the rest to duplicate_of (history kept).

    Raw files are never touched.
    """
    import tempfile
    nfc = lambda s: unicodedata.normalize("NFC", s or "")  # noqa: E731
    vault = vault_path(config)
    processed = vault / rel(config, "processedFolder", "00_Inbox/Processed")
    backup: list[Path | None] = [None]

    def _backup_unlink(mk: Path) -> None:
        if backup[0] is None:
            backup[0] = Path(tempfile.mkdtemp(prefix="lmv-dedup-markers-"))
        shutil.copy2(mk, backup[0] / mk.name)
        mk.unlink()

    def _load_all() -> list[tuple[Path, dict[str, Any]]]:
        out: list[tuple[Path, dict[str, Any]]] = []
        if processed.exists():
            for mk in sorted(processed.glob("*.json")):
                try:
                    out.append((mk, json.loads(mk.read_text(encoding="utf-8"))))
                except (ValueError, OSError):
                    continue
        return out

    # Stage 1: markers for the SAME raw (NFC/NFD filename dupes = same memo processed
    # twice). Keep one (prefer a structured/canonical marker, else oldest), delete the
    # rest with backup. Raw files are untouched.
    by_raw: dict[str, list[tuple[Path, dict[str, Any]]]] = {}
    for mk, d in _load_all():
        # 링크별 노트 마커(bundle_url)는 같은 raw에서 여러 개가 정상이다 — 링크까지 묶어 구분한다
        key = nfc(d.get("raw", "")) + (("#" + nfc(d["bundle_url"])) if d.get("bundle_url") else "")
        by_raw.setdefault(key, []).append((mk, d))
    removed: list[str] = []
    for rr, members in by_raw.items():
        if not rr or len(members) < 2:
            continue
        members.sort(key=lambda x: (0 if x[1].get("structured") else 1, x[1].get("processed_at", "")))
        for mk, _ in members[1:]:
            removed.append(mk.name)
            if args.apply:
                _backup_unlink(mk)

    # Stage 2: markers (different raws) for the SAME structured note = same content
    # re-captured. Keep oldest as canonical; convert the rest to duplicate_of.
    groups: dict[str, list[tuple[str, Path, dict[str, Any]]]] = {}
    for mk, d in _load_all():
        if d.get("duplicate_of"):
            continue
        s = nfc(d.get("structured", ""))
        if s:
            groups.setdefault(s, []).append((d.get("processed_at", ""), mk, d))
    converted: list[str] = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda x: x[0])  # oldest = canonical
        canonical = members[0][2].get("structured", "")
        for _, mk, d in members[1:]:
            converted.append(mk.name)
            if args.apply:
                new = {k: v for k, v in d.items() if k != "structured"}
                new["duplicate_of"] = canonical
                new.setdefault("plan", {})
                new["plan"]["memory_type"] = "duplicate"
                atomic_write_text(mk, json.dumps(new, ensure_ascii=False, indent=2))
    print(json.dumps({"removed_same_raw": len(removed), "converted_same_note": len(converted),
                      "backup": str(backup[0]) if backup[0] else "", "applied": bool(args.apply)},
                     ensure_ascii=False, indent=2))


def reclassify(args: argparse.Namespace, config: dict[str, Any], config_path: Path) -> None:
    """Re-file an already-structured note to a new memory_type (full move).

    Moves the note to the new type's folder, updates its marker (structured +
    plan), rewrites every `[[old-path]]` wikilink across the vault to the new
    path (so MOCs/links don't break), and records a learning decision when
    --signal is given (a signal confirmed twice auto-classifies later). Raw notes
    are never touched. Dry-run by default; --apply writes (with backup).
    """
    import tempfile
    nfc = lambda s: unicodedata.normalize("NFC", s or "")  # noqa: E731
    vault = vault_path(config)
    note_path = Path(args.note).expanduser()
    if not note_path.is_absolute():
        note_path = vault / args.note
    if not note_path.exists():
        raise SystemExit(f"Note not found: {note_path}")

    old_rel = relative_to_vault(note_path, vault)
    meta, body = parse_frontmatter(note_path.read_text(encoding="utf-8"))
    new_type = args.type
    new_folder = args.folder or FOLDER_BY_TYPE.get(new_type, "10_Daily")
    title = args.title or note_path.stem
    source_raw = meta.get("source_raw", "")
    if isinstance(source_raw, list):  # 통합된 노트는 source_raw가 목록 — 첫 항목이 원래 노트의 raw (2026-10-13)
        source_raw = source_raw[0] if source_raw else ""
    new_rel_preview = f"{new_folder}/{safe_name(title, new_type)}.md"

    if not args.apply:
        # Count wikilinks that would be rewritten (best-effort preview).
        old_link = old_rel[:-3] if old_rel.endswith(".md") else old_rel
        would_links = sum(
            1 for md in vault.rglob("*.md")
            if f"[[{old_link}" in (md.read_text(encoding="utf-8", errors="ignore"))
        )
        print(json.dumps({"dry_run": True, "note": old_rel, "to_type": new_type,
                          "to_folder": new_folder, "wikilinks_to_update": would_links,
                          "signal": args.signal or ""}, ensure_ascii=False, indent=2))
        return

    # 1) Create the note in the new folder (keep frontmatter, bump memory_type).
    fields = dict(meta)
    fields["memory_type"] = new_type
    fields["lint_method"] = "user_reclassified"
    fields["needs_review"] = False
    fields["updated_at"] = now_local().isoformat(timespec="seconds")
    new_path = create_structured_note(vault, new_folder, title, fields, body, on_conflict="unique")
    new_rel = relative_to_vault(new_path, vault)
    moved = nfc(new_rel) != nfc(old_rel)

    # 볼트 규칙은 "파일명 = H1 정확히 일치"인데, 이름만 바꾸면 본문 H1 은 옛 제목으로 남는다.
    # 파일이 실제로 만들어진 뒤에야 최종 이름(충돌 시 -해시 접미사)이 정해지므로 여기서 맞춘다.
    # (2026-08-30 수정. 그전에는 이름을 바꿀 때마다 손으로 고쳐야 했다.)
    h1_updated = False
    if nfc(new_path.stem) != nfc(note_path.stem):
        note_text = new_path.read_text(encoding="utf-8")
        synced, n = re.subn(r"^# .+$", "# " + new_path.stem, note_text, count=1, flags=re.M)
        if n and synced != note_text:
            atomic_write_text(new_path, synced)
            h1_updated = True

    # 2) Update the marker. 먼저 structured가 이 노트인 마커를 찾는다 — 묶음 메모의 링크별 노트는
    #    source_raw가 묶음과 같아서, raw로 찾으면 묶음 노트 마커를 덮어쓴다 (2026-11-24).
    marker_updated = ""
    processed_dir = vault / rel(config, "processedFolder", "00_Inbox/Processed")
    mk = None
    if processed_dir.exists():
        for cand in processed_dir.glob("*.json"):
            try:
                if nfc(json.loads(cand.read_text(encoding="utf-8")).get("structured", "")) == nfc(old_rel):
                    mk = cand
                    break
            except (ValueError, OSError):
                continue
    raw_rel = _link_to_relpath(source_raw)
    if mk is None and raw_rel:
        mid = hashlib.sha1(raw_rel.encode("utf-8")).hexdigest()[:16]
        mk = processed_dir / f"{mid}.json"
    if mk is not None:
        if mk.exists():
            try:
                d = json.loads(mk.read_text(encoding="utf-8"))
                d["structured"] = new_rel
                d.setdefault("plan", {})
                d["plan"]["memory_type"] = new_type
                d["plan"]["folder"] = new_folder
                atomic_write_text(mk, json.dumps(d, ensure_ascii=False, indent=2))
                marker_updated = mk.name
            except (ValueError, OSError):
                pass

    # 3) Rewrite [[old]] -> [[new]] across the vault (keep MOCs/links intact).
    old_link = old_rel[:-3] if old_rel.endswith(".md") else old_rel
    new_link = new_rel[:-3] if new_rel.endswith(".md") else new_rel
    links_updated = 0
    if moved and nfc(old_link) != nfc(new_link):
        for md in vault.rglob("*.md"):
            if nfc(relative_to_vault(md, vault)) == nfc(new_rel):
                continue
            try:
                txt = md.read_text(encoding="utf-8")
            except OSError:
                continue
            if f"[[{old_link}" in txt:
                # 옵시디언은 같은 노트를 네 가지로 쓴다: [[경로]] · [[경로|표시]] ·
                # [[경로.md]] · [[경로.md|표시]]. 데일리 인덱스가 쓰는 것이 `.md|` 형태라
                # 이 둘을 빠뜨리면 이름을 바꿀 때마다 링크가 조용히 깨진다 (2026-08-30 수정).
                new_txt = txt
                for suffix in (".md]]", ".md|", "]]", "|"):
                    new_txt = new_txt.replace(f"[[{old_link}{suffix}", f"[[{new_link}{suffix}")
                if new_txt != txt:
                    atomic_write_text(md, new_txt)
                    links_updated += 1

    # 4) Remove the old note (with backup) when it actually moved.
    backup = ""
    if moved and note_path.exists():
        bdir = Path(tempfile.mkdtemp(prefix="lmv-reclassify-"))
        shutil.copy2(note_path, bdir / note_path.name)
        note_path.unlink()
        backup = str(bdir)

    # 5) Learn (signal -> type) so similar memos auto-classify later.
    decision = {"recorded": False}
    if args.signal:
        try:
            import rules as rules_mod
            store = rules_mod.from_config(config_path)
            store.add_decision(args.signal, new_type, new_folder, source_raw, by="reclassify")
            decision = {"recorded": True, "signal": rules_mod.normalize_signal(args.signal)}
        except Exception as exc:  # noqa: BLE001
            decision = {"recorded": False, "error": str(exc)[:200]}

    # 6) 'save'가 됐고 링크가 여러 개면 묶음으로 나눈다 (2026-12-25). 링크별 노트는 건너뛴다.
    bundle_result: dict[str, Any] | None = None
    if new_type == "save" and mk is not None and mk.exists():
        try:
            bundle_result = split_saved_note(vault, processed_dir, mk, apply=True)
        except (ValueError, OSError) as exc:
            bundle_result = {"error": str(exc)[:200]}

    print(json.dumps({"reclassified": old_rel, "to": new_rel, "memory_type": new_type,
                      "marker_updated": marker_updated, "links_updated": links_updated,
                      "h1_updated": h1_updated, "bundle_split": bundle_result,
                      "backup": backup, "decision": decision}, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Life Memory Vault MVP CLI")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="Path to memory-config.json")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Create vault folder structure and system notes")

    save = sub.add_parser("save", help="Save a raw memory note")
    save.add_argument("text", nargs="?", default="", help="Text to capture. Reads stdin if omitted.")
    save.add_argument("--source", default="manual", help="Capture source, e.g. telegram, macbook, codex")
    save.add_argument("--url", default="", help="Source URL")
    save.add_argument("--file", default="", help="Optional local attachment path")
    save.add_argument("--title", default="", help="Optional note title")
    save.add_argument("--raw-type", default="", help="Override inferred raw type")
    save.add_argument("--sensitivity", default="normal", help="normal or private")

    lint = sub.add_parser("lint", help="Create lightweight structured notes for pending raw notes")
    lint.add_argument("--force", action="store_true", help="Reprocess notes with existing processed markers")

    seek_parser = sub.add_parser("seek", help="Search memory vault markdown (scored, filterable)")
    seek_parser.add_argument("query")
    seek_parser.add_argument("--limit", type=int, default=10)
    seek_parser.add_argument("--type", default="", help="Filter by memory_type")
    seek_parser.add_argument("--tag", default="", help="Filter by tag/hashtag")
    seek_parser.add_argument("--since", default="", help="Only notes with updated_at/captured_at >= this ISO date prefix (e.g. 2026-01)")
    seek_parser.add_argument("--include-expired", action="store_true",
                             help="기본적으로 검색에서 빼는 #링크만료 노트도 함께 찾는다")

    sub.add_parser("digest", help="Report raw/processed counts")
    sub.add_parser("doctor", help="Check local tool readiness")

    prune = sub.add_parser("prune-orphans", help="Find/remove orphan & ghost structured notes (e.g. Drive-restored leftovers)")
    prune.add_argument("--apply", action="store_true", help="Delete with backup. Default: dry-run report.")

    dedup = sub.add_parser("dedup-markers", help="같은 노트를 가리키는 중복 마커를 duplicate_of로 전환")
    dedup.add_argument("--apply", action="store_true", help="실제 전환. 기본은 dry-run 보고.")

    recl = sub.add_parser("reclassify", help="이미 분류된 노트를 다른 memory_type으로 재분류 (이동+마커+링크+학습)")
    recl.add_argument("note", help="대상 구조화 노트 경로 (볼트 상대 또는 절대)")
    recl.add_argument("--type", required=True, dest="type", help="새 memory_type")
    recl.add_argument("--signal", default="", help="학습할 키워드 (2회 일관 시 자동 분류)")
    recl.add_argument("--folder", default="", help="대상 폴더 (기본: 타입별 기본 폴더)")
    recl.add_argument("--title", default="", help="제목 변경 (기본: 기존 파일명 유지)")
    recl.add_argument("--apply", action="store_true", help="실제 적용. 기본은 dry-run 보고.")

    bsplit = sub.add_parser("bundle-split", help="뒤늦게 'save'가 된 여러 링크 메모를 묶음+링크별 노트로 나눔 (기본 미리보기)")
    bsplit.add_argument("--note", default="", help="이 노트 하나만 (볼트 상대 경로). 없으면 --since 이후 메모 전체")
    bsplit.add_argument("--since", default=BUNDLE_SWEEP_SINCE, help=f"자동 쓸기 시작일 (기본 {BUNDLE_SWEEP_SINCE}, 규칙이 생긴 날)")
    bsplit.add_argument("--title-for", action="append", metavar="URL=제목", help="링크별 노트 제목 지정 (여러 번 가능)")
    bsplit.add_argument("--keep-one", default="", metavar="이유", help="사실상 도구 하나 → 나누지 않음(이미 나뉘었으면 되돌림). --note 필수 (D-030)")
    bsplit.add_argument("--apply", action="store_true", help="실제 적용. 기본은 미리보기.")

    enrich_p = sub.add_parser("enrich", help="URL 메모에 제목/대표이미지/발췌를 보강 (트랙 A)")
    enrich_grp = enrich_p.add_mutually_exclusive_group()
    enrich_grp.add_argument("--limit", type=int, default=5, help="처리 최대 건수 (무인 기본 5)")
    enrich_grp.add_argument("--all", action="store_true", help="대기 전체 처리 (온디맨드)")
    enrich_p.add_argument("--force", action="store_true", help="이미 처리된 것도 재처리")
    enrich_p.add_argument("--dry-run", action="store_true", help="후보만 보고, 변경 없음")
    enrich_p.add_argument(
        "--status",
        choices=["failed", "extracted", "summarized", "duplicate_url", "skipped", "empty"],
        help="이 상태인 마커 목록만 출력 (처리 없음; --status failed 로 실패 목록 확인)",
    )

    ext_media = sub.add_parser("extract-media", help="이미지/PDF 첨부 메모에서 텍스트 추출 (OCR·PDF파싱)")
    ext_grp = ext_media.add_mutually_exclusive_group()
    ext_grp.add_argument("--limit", type=int, default=3, help="처리 최대 건수 (무인 기본 3)")
    ext_grp.add_argument("--all", action="store_true", help="대기 전체 처리 (온디맨드)")
    ext_media.add_argument("--force", action="store_true", help="이미 처리된 것도 재처리")
    ext_media.add_argument("--dry-run", action="store_true", help="후보만 보고, 변경 없음")

    discover_p = sub.add_parser("discover", help="태그 클러스터 스코어링 — 큐레이터형 '발견한 연결' 후보 (그래프 레이어 F)")
    discover_p.add_argument("--min-cluster", type=int, default=3, help="후보로 볼 최소 클러스터 크기")
    discover_p.add_argument("--max-cluster", type=int, default=20, help="이보다 크면 분류 버킷으로 보고 제외")
    discover_p.add_argument("--top-n", type=int, default=3, help="상위 몇 개까지 뽑을지")

    sub.add_parser("home-update", help="90_System/홈.md 통계 블록을 현재 digest 수치로 갱신")

    moc_p = sub.add_parser("moc-sync", help="MOC(Ideas·Life-Memory)에 빠진 노트를 찾아 등록 (기본 dry-run)")
    moc_p.add_argument("--apply", action="store_true", help="실제로 MOC·마커에 쓴다")
    moc_p.add_argument("--recent-days", type=int, default=14, help="Life-Memory-MOC 최근 목록에 넣을 저장일 범위")
    moc_p.add_argument("--wait-days", type=int, default=3, help="enrich 요약을 기다리는 최대 일수")
    moc_p.add_argument("--descriptions", help="노트 경로 → 한 줄 설명 JSON (자동 설명 대신 사용)")
    moc_p.add_argument("--today", help=argparse.SUPPRESS)
    moc_p.add_argument("--verbose", action="store_true", help="추가될 줄을 모두 출력")

    lb_p = sub.add_parser("link-backlog", help="`## 관련`이 빈 옛 노트를 최근 것부터 고른다 (읽기 전용, 연결 백필용)")
    lb_p.add_argument("--limit", type=int, default=25)

    verify_p = sub.add_parser("verify", help="노트·요약·링크가 제자리에 맞게 들어갔는지 채점 (읽기 전용)")
    verify_p.add_argument("--days", type=int, help="최근 N일 안에 처리·요약된 노트만")
    verify_p.add_argument("--since", help="이 날짜(YYYY-MM-DD) 이후 처리·요약된 노트만")
    verify_p.add_argument("--json", help="전체 결과를 이 파일에 JSON으로 저장")
    verify_p.add_argument("--verbose", action="store_true", help="문제 목록을 모두 출력")

    mw_p = sub.add_parser("model-watch", help="밤 작업 AI 모델의 새 버전 확인 (묻기만 함, --apply는 승인 후에만)")
    mw_p.add_argument("--force", action="store_true", help="7일 주기를 무시하고 지금 확인")
    mw_p.add_argument("--dry-run", action="store_true", help="알림 없이 후보만 출력")
    mw_p.add_argument("--apply", nargs="+", help="승인된 작업 이름(또는 all)의 모델을 새 버전으로 바꿈")

    review = sub.add_parser("review", help="List or resolve 00_Inbox/Review items")
    rsub = review.add_subparsers(dest="review_command", required=True)
    rsub.add_parser("list", help="List pending Review items")
    resolve = rsub.add_parser("resolve", help="Resolve a Review note into a structured note (+ record decision)")
    resolve.add_argument("file", help="Review filename under 00_Inbox/Review (or a path)")
    resolve.add_argument("--type", required=True, dest="type", help="Confirmed memory_type")
    resolve.add_argument("--signal", default="", help="Keyword to learn (records a decision for ③d)")
    resolve.add_argument("--folder", default="", help="Override target folder")
    resolve.add_argument("--title", default="", help="Override note title")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    config_path = Path(args.config).expanduser()
    config = load_config(config_path)
    if args.command == "init":
        init_vault(config)
    elif args.command == "save":
        save_raw(args, config)
    elif args.command == "lint":
        lint_vault(args, config)
    elif args.command == "seek":
        seek(args, config)
    elif args.command == "digest":
        digest(config)
    elif args.command == "doctor":
        doctor(config, config_path)
    elif args.command == "prune-orphans":
        prune_orphans(args, config)
    elif args.command == "dedup-markers":
        dedup_markers(args, config)
    elif args.command == "reclassify":
        reclassify(args, config, config_path)
    elif args.command == "bundle-split":
        bundle_split(args, config)
    elif args.command == "enrich":
        from enrich import enrich_vault
        enrich_vault(args, config)
    elif args.command == "extract-media":
        from extract_media import extract_media_vault
        print(json.dumps(extract_media_vault(args, config), ensure_ascii=False, indent=2))
    elif args.command == "discover":
        from discover import discover_candidates
        result = discover_candidates(config, min_cluster=args.min_cluster, max_cluster=args.max_cluster, top_n=args.top_n)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == "home-update":
        home_update(config)
    elif args.command == "moc-sync":
        from moc_sync import moc_sync
        print(json.dumps(moc_sync(args, config), ensure_ascii=False, indent=2))
    elif args.command == "link-backlog":
        from link_backlog import link_backlog
        print(json.dumps(link_backlog(args, config), ensure_ascii=False, indent=2))
    elif args.command == "verify":
        from verify import verify
        print(json.dumps(verify(args, config), ensure_ascii=False, indent=2))
    elif args.command == "model-watch":
        from model_watch import model_watch
        print(json.dumps(model_watch(args, config), ensure_ascii=False, indent=2))
    elif args.command == "review":
        if args.review_command == "list":
            review_list(config)
        elif args.review_command == "resolve":
            review_resolve(args, config, config_path)


if __name__ == "__main__":
    main()
