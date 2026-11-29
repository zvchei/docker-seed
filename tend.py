#!/usr/bin/env python3
"""
tend.py — Fetches all assets listed in assets.json into the assets/ directory
in the current working directory.
Run this after sow.py and before harvest.py / docker-compose build.
Files already present in assets/ are skipped. Pending assets are downloaded
concurrently (up to MAX_WORKERS at a time); each worker thread periodically
reports its progress, and the main thread redraws one live bar per download.
"""

import json
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

WORK_DIR: Path = Path.cwd()
ASSETS_FILE: Path = WORK_DIR / "assets.json"
ASSETS_DIR: Path = WORK_DIR / "assets"

MAX_WORKERS: int = 8
BAR_WIDTH: int = 30
REFRESH_SECONDS: float = 0.15

# Worker threads only ever write their own filename's entry; the main thread
# only ever reads. A lock still guards the dict against concurrent read/write
# races on the underlying hash table itself.
_state_lock = threading.Lock()


def _render_bar(filename: str, pct: int) -> str:
    filled = pct * BAR_WIDTH // 100
    bar = "█" * filled + "░" * (BAR_WIDTH - filled)
    return f"  \033[34m⬇\033[0m  {filename}\n     [{bar}] {pct:3d}%"


def _render_done(filename: str) -> str:
    return f"  \033[32m✓\033[0m  {filename}\n     [{'█' * BAR_WIDTH}] 100%"


def _render_error(filename: str, error: str) -> str:
    return f"  \033[31m✗\033[0m  Failed to fetch {filename}: {error}\n     "


def _make_progress(state: dict[str, int], filename: str) -> Callable[[int, int, int], None]:
    def _progress(block_count: int, block_size: int, total_size: int) -> None:
        if total_size <= 0:
            return
        downloaded = min(block_count * block_size, total_size)
        pct = downloaded * 100 // total_size
        with _state_lock:
            state[filename] = pct

    return _progress


def _fetch_one(item: dict[str, str], state: dict[str, int]) -> tuple[str, bool]:
    """Download a single asset. Returns (filename, success)."""
    url: str = item["url"]
    filename: str = item["filename"]
    dest: Path = ASSETS_DIR / filename

    try:
        urllib.request.urlretrieve(url, dest, reporthook=_make_progress(state, filename))
    except Exception as e:
        if dest.exists():
            dest.unlink()
        with _state_lock:
            state[filename] = -1
            state[f"{filename}:error"] = str(e)
        return filename, False

    with _state_lock:
        state[filename] = 100
    return filename, True


def _run_with_progress(pending: list[dict[str, str]]) -> int:
    """Download `pending` assets concurrently, drawing a live progress bar per
    file. Returns the number of failed downloads."""
    order: list[str] = [item["filename"] for item in pending]
    state: dict[str, int] = {item["filename"]: 0 for item in pending}
    errors: dict[str, str] = {}

    def snapshot_lines() -> list[str]:
        lines = []
        with _state_lock:
            pct_by_name = {name: state[name] for name in order}
            error_by_name = dict(errors)
        for filename in order:
            pct = pct_by_name[filename]
            if filename in error_by_name:
                lines.append(_render_error(filename, error_by_name[filename]))
            elif pct >= 100:
                lines.append(_render_done(filename))
            else:
                lines.append(_render_bar(filename, max(pct, 0)))
        return lines

    print(f"  Fetching {len(pending)} asset(s)...")
    for filename in order:
        print(_render_bar(filename, 0))
    num_lines = len(order) * 2

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(pending))) as pool:
        futures = [pool.submit(_fetch_one, item, state) for item in pending]
        seen: set[str] = set()
        while True:
            any_running = False
            for f in futures:
                if not f.done():
                    any_running = True
                    continue
                filename, success = f.result()
                if not success and filename not in seen:
                    with _state_lock:
                        errors[filename] = state.get(f"{filename}:error", "unknown error")
                seen.add(filename)

            sys.stdout.write(f"\033[{num_lines}F")
            for line in snapshot_lines():
                for segment in line.split("\n"):
                    sys.stdout.write("\033[2K" + segment + "\n")
            sys.stdout.flush()

            if not any_running:
                break
            time.sleep(REFRESH_SECONDS)

    return len(errors)


def main() -> None:
    if not ASSETS_FILE.exists():
        print("No assets.json found — nothing to fetch.")
        return

    with open(ASSETS_FILE) as f:
        assets: list[dict[str, str]] = json.load(f)

    if not assets:
        print("assets.json is empty — nothing to fetch.")
        return

    ASSETS_DIR.mkdir(exist_ok=True)

    pending: list[dict[str, str]] = []
    for item in assets:
        filename: str = item["filename"]
        if (ASSETS_DIR / filename).exists():
            print(f"  \033[37m◦\033[0m  {filename} (already present, skipping)")
        else:
            pending.append(item)

    errors: int = _run_with_progress(pending) if pending else 0

    if errors:
        print(f"\n\033[31m✗\033[0m  {errors} asset(s) failed to download.")
        sys.exit(1)
    else:
        print(f"\n\033[32m✓\033[0m  All assets ready.")


if __name__ == "__main__":
    main()
