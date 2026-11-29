import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import tend


def _fake_urlretrieve_factory(
    *,
    delay: float = 0.0,
    fail_filenames: set[str] = frozenset(),
    active_counter: list[int] | None = None,
    max_active: list[int] | None = None,
    lock: "threading.Lock | None" = None,
):
    """Builds a drop-in replacement for urllib.request.urlretrieve that writes
    a small fixed payload instead of hitting the network, optionally raising
    for specific filenames and/or tracking how many calls overlap in time."""

    def _fake_urlretrieve(url: str, filename, reporthook=None) -> None:
        name = Path(filename).name
        if active_counter is not None and lock is not None:
            with lock:
                active_counter[0] += 1
                max_active[0] = max(max_active[0], active_counter[0])
        if reporthook is not None:
            reporthook(0, 100, 100)
        if delay:
            time.sleep(delay)
        if reporthook is not None:
            reporthook(1, 100, 100)
        if active_counter is not None and lock is not None:
            with lock:
                active_counter[0] -= 1
        if name in fail_filenames:
            raise OSError(f"simulated failure for {name}")
        Path(filename).write_text("payload")

    return _fake_urlretrieve


class TendDownloadTests(unittest.TestCase):
    def _run_tend(self, assets: list[dict[str, str]], **fake_kwargs):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        work_dir = Path(tmp)
        assets_file = work_dir / "assets.json"
        assets_dir = work_dir / "assets"
        assets_file.write_text(json.dumps(assets))

        with (
            patch.object(tend, "ASSETS_FILE", assets_file),
            patch.object(tend, "ASSETS_DIR", assets_dir),
            patch(
                "urllib.request.urlretrieve",
                side_effect=_fake_urlretrieve_factory(**fake_kwargs),
            ),
        ):
            try:
                tend.main()
                exit_code = 0
            except SystemExit as e:
                exit_code = e.code
        return exit_code, assets_dir

    def test_all_assets_downloaded(self) -> None:
        assets = [
            {"url": "http://example.test/a", "filename": "a.bin"},
            {"url": "http://example.test/b", "filename": "b.bin"},
            {"url": "http://example.test/c", "filename": "c.bin"},
        ]
        exit_code, assets_dir = self._run_tend(assets)
        self.assertEqual(exit_code, 0)
        for item in assets:
            self.assertTrue((assets_dir / item["filename"]).exists())

    def test_already_present_assets_are_skipped(self) -> None:
        assets = [{"url": "http://example.test/a", "filename": "a.bin"}]
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            assets_file = work_dir / "assets.json"
            assets_dir = work_dir / "assets"
            assets_dir.mkdir()
            (assets_dir / "a.bin").write_text("already here")
            assets_file.write_text(json.dumps(assets))

            with (
                patch.object(tend, "ASSETS_FILE", assets_file),
                patch.object(tend, "ASSETS_DIR", assets_dir),
                patch("urllib.request.urlretrieve") as mock_urlretrieve,
            ):
                tend.main()
                mock_urlretrieve.assert_not_called()
            self.assertEqual((assets_dir / "a.bin").read_text(), "already here")

    def test_failed_download_is_counted_and_removed(self) -> None:
        assets = [
            {"url": "http://example.test/a", "filename": "a.bin"},
            {"url": "http://example.test/bad", "filename": "bad.bin"},
        ]
        exit_code, assets_dir = self._run_tend(assets, fail_filenames={"bad.bin"})
        self.assertEqual(exit_code, 1)
        self.assertTrue((assets_dir / "a.bin").exists())
        self.assertFalse((assets_dir / "bad.bin").exists())

    def test_downloads_run_concurrently(self) -> None:
        """With a shared delay, an observed overlap above 1 proves multiple
        downloads execute in parallel rather than sequentially."""
        assets = [
            {"url": "http://example.test/a", "filename": "a.bin"},
            {"url": "http://example.test/b", "filename": "b.bin"},
            {"url": "http://example.test/c", "filename": "c.bin"},
        ]
        active_counter = [0]
        max_active = [0]
        lock = threading.Lock()
        exit_code, _ = self._run_tend(
            assets,
            delay=0.05,
            active_counter=active_counter,
            max_active=max_active,
            lock=lock,
        )
        self.assertEqual(exit_code, 0)
        self.assertGreater(max_active[0], 1)

    def test_no_assets_file_is_a_noop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            with patch.object(tend, "ASSETS_FILE", work_dir / "assets.json"):
                tend.main()  # should not raise

    def test_empty_assets_file_is_a_noop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            assets_file = work_dir / "assets.json"
            assets_file.write_text("[]")
            with patch.object(tend, "ASSETS_FILE", assets_file):
                tend.main()  # should not raise


if __name__ == "__main__":
    unittest.main()
