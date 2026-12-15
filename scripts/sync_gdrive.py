"""Idempotent Google Drive sync script for the project (excludes secrets & local DB).

Usage:
    python scripts/sync_gdrive.py
    python scripts/sync_gdrive.py --folder-name "财务自由计算器"
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]

EXCLUDED_DIRS = {
    "data",
    "__pycache__",
    ".git",
    ".venv",
    "venv",
    ".pytest_cache",
    ".mypy_cache",
}

EXCLUDED_FILES = {
    ".env",
    ".DS_Store",
    "Thumbs.db",
}

EXCLUDED_SUFFIXES = (
    ".db",
    ".db-wal",
    ".db-shm",
    ".pyc",
    ".pyo",
    ".log",
)

FOLDER_MIME = "application/vnd.google-apps.folder"


def _run_gdrive(args: list[str], expect_json: bool = False, retries: int = 4) -> Any:
    gdrive_bin = shutil.which("gdrive") or "gdrive"
    cmd = [gdrive_bin] + args + (["--json"] if expect_json and "--json" not in args else [])
    last_err = ""
    for attempt in range(retries + 1):
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0:
            out = proc.stdout.strip()
            if not expect_json:
                return out
            if not out:
                return []
            return json.loads(out)

        last_err = proc.stderr.strip() or proc.stdout.strip()
        low = last_err.lower()
        is_rate_limit = any(
            kw in low for kw in ("ratelimitexceeded", "quota exceeded", "429", "userratelimitexceeded")
        )
        is_transient = is_rate_limit or any(
            kw in low
            for kw in ("502", "503", "500", "eof", "timeout", "connection", "backend error")
        )
        if not is_transient or attempt >= retries:
            break
        delay = (15.0 * (attempt + 1)) if is_rate_limit else (2.0 * (attempt + 1))
        print(f"[等待重试 {delay:.0f}s] {last_err[:120]}", flush=True)
        time.sleep(delay)

    raise RuntimeError(f"Command failed ({' '.join(cmd)}): {last_err}")


def _list_children(folder_id: str | None = None) -> list[dict[str, Any]]:
    if folder_id:
        data = _run_gdrive(["readonly", "ls", folder_id, "--max", "0"], expect_json=True)
    else:
        data = _run_gdrive(["readonly", "ls", "--max", "0"], expect_json=True)
    return data if isinstance(data, list) else []


def _extract_id_from_text(text: str) -> str | None:
    if not text:
        return None
    m = re.search(r"ID:\s*([A-Za-z0-9_-]+)", text)
    if m:
        return m.group(1)
    if text.strip().startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict) and obj.get("id"):
                return str(obj["id"])
        except json.JSONDecodeError:
            pass
    return None


def _ensure_folder(folder_name: str, parent_id: str | None = None) -> tuple[str, bool]:
    """Return (folder_id, was_created)."""
    items = _list_children(parent_id)
    for item in items:
        if item.get("name") == folder_name and item.get("mimeType") == FOLDER_MIME:
            return str(item["id"]), False

    cmd = ["mutate", "mkdir", folder_name]
    if parent_id:
        cmd.extend(["--parent", parent_id])
    out = _run_gdrive(cmd, expect_json=False)
    parsed_id = _extract_id_from_text(str(out))
    if parsed_id:
        return parsed_id, True

    # Fallback: re-list parent folder to obtain newly created folder ID
    items_after = _list_children(parent_id)
    for item in items_after:
        if item.get("name") == folder_name and item.get("mimeType") == FOLDER_MIME:
            return str(item["id"]), True

    raise RuntimeError(f"Created folder '{folder_name}' but could not resolve its ID (out={out!r})")


def _is_excluded(path: Path) -> bool:
    rel = path.relative_to(PROJECT_ROOT)
    for part in rel.parts[:-1]:
        if part in EXCLUDED_DIRS:
            return True
    name = path.name
    if path.is_dir():
        return name in EXCLUDED_DIRS
    if name in EXCLUDED_FILES or name.endswith(EXCLUDED_SUFFIXES):
        return True
    return False


def sync_directory(
    local_dir: Path,
    drive_folder_id: str,
    stats: dict[str, int],
    skip_existing: bool = False,
) -> None:
    existing_items = _list_children(drive_folder_id)
    folder_map = {
        str(it["name"]): str(it["id"])
        for it in existing_items
        if it.get("mimeType") == FOLDER_MIME
    }
    file_map = {
        str(it["name"]): str(it["id"])
        for it in existing_items
        if it.get("mimeType") != FOLDER_MIME
    }

    entries = sorted(local_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    for entry in entries:
        if _is_excluded(entry):
            stats["skipped"] += 1
            continue

        if entry.is_dir():
            sub_id = folder_map.get(entry.name)
            if not sub_id:
                sub_id, created = _ensure_folder(entry.name, parent_id=drive_folder_id)
                if created:
                    stats["folders_created"] += 1
                    print(f"[目录新建] {entry.relative_to(PROJECT_ROOT)} -> {sub_id}", flush=True)
                    time.sleep(0.4)
            else:
                print(f"[目录复用] {entry.relative_to(PROJECT_ROOT)} -> {sub_id}", flush=True)
            sync_directory(entry, sub_id, stats, skip_existing=skip_existing)
        elif entry.is_file():
            rel = entry.relative_to(PROJECT_ROOT)
            existing_id = file_map.get(entry.name)
            if existing_id:
                if skip_existing:
                    stats["skipped_existing"] += 1
                    print(f"[已存在跳过] {rel}", flush=True)
                    continue
                _run_gdrive(["mutate", "update", existing_id, str(entry)], expect_json=False)
                stats["updated"] += 1
                print(f"[覆盖更新] {rel}", flush=True)
                time.sleep(0.4)
            else:
                _run_gdrive(["mutate", "upload", str(entry), "--parent", drive_folder_id], expect_json=False)
                stats["uploaded"] += 1
                print(f"[首次上传] {rel}", flush=True)
                time.sleep(0.4)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync project files to Google Drive.")
    parser.add_argument("--folder-name", default="财务自由计算器", help="Target Google Drive root folder name")
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip files that already exist on Drive (useful for resuming an interrupted initial upload)",
    )
    args = parser.parse_args()

    print(f"开始同步项目到 Google Drive 目录「{args.folder_name}」...", flush=True)
    print(f"本地根目录: {PROJECT_ROOT}", flush=True)
    root_id, created = _ensure_folder(args.folder_name, parent_id=None)
    print(f"目标 Drive 文件夹 ID: {root_id} ({'新建' if created else '已存在，将覆盖同步'})\n", flush=True)

    stats = {"folders_created": 0, "uploaded": 0, "updated": 0, "skipped_existing": 0, "skipped": 0}
    sync_directory(PROJECT_ROOT, root_id, stats, skip_existing=args.skip_existing)

    url_out = _run_gdrive(["readonly", "url", root_id], expect_json=False)
    print("\n=== 同步完成 ===", flush=True)
    print(
        f"新建子目录: {stats['folders_created']} | 首次上传: {stats['uploaded']} | "
        f"覆盖更新: {stats['updated']} | 已存在跳过: {stats['skipped_existing']} | "
        f"安全跳过(私密/缓存): {stats['skipped']}",
        flush=True,
    )
    print(f"Google Drive 目录链接: {url_out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
