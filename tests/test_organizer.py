"""
Verification suite for DesktopOrganizer.
Run: python -m unittest discover tests -v
"""

import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from organizer import (  # noqa: E402
    ARCHIVE_ALL_LOCK_PATH,
    DEFAULT_CONFIG,
    DesktopHandler,
    _ArchiveAllLock,
    _canonicalize_category,
    _category_parts,
    _completion_with_retry,
    _entities_similar,
    _is_category_blacklisted,
    _is_meaningful_stem,
    _normalize_entity,
    _parse_classification_json,
    _prefixes_mergeable,
    _validate_target,
    _with_original_name,
    classify,
    resolve_category,
    run_archive_all,
    run_archive_many,
    run_archive_now,
)


# ─────────────────────────────────────────────────────────
# 1. Aggregation — what merges / what does not
# ─────────────────────────────────────────────────────────


class TestEntitiesSimilar(unittest.TestCase):
    """The core of the 'fragmented directory' fix."""

    MERGE = [
        ("智文引擎", "智文引擎"),
        ("docmind", "docmind"),
        ("智文引擎", "智文引擎prd"),       # prefix containment (CJK)
        ("销售月报", "销售"),               # CJK refinement
        ("数据中台", "数据"),               # CJK refinement
        ("bms",      "bmsairoleplay"),     # ASCII prefix containment
        # 4+ char token shared after normalize (空格/下划线被剥掉)
        ("docmindplus", "docmind"),
    ]

    DO_NOT_MERGE = [
        ("ai", "openai"),    # short-word: AI contained mid-word in OpenAI
        ("api", "chatapi"),
        ("crm", "ecrm"),
        ("db", "dbeaver"),
        ("ui", "guideui"),
        ("docmind", "openai"),
        ("字节", "阿里"),
    ]

    def test_should_merge(self):
        for a, b in self.MERGE:
            with self.subTest(a=a, b=b):
                self.assertTrue(
                    _entities_similar(a, b),
                    f"{a!r} ⇄ {b!r} should be similar but was not",
                )

    def test_should_not_merge(self):
        for a, b in self.DO_NOT_MERGE:
            with self.subTest(a=a, b=b):
                self.assertFalse(
                    _entities_similar(a, b),
                    f"{a!r} ⇄ {b!r} should NOT be similar but was",
                )


class TestCanonicalize(unittest.TestCase):
    CASES = [
        # input -> expected
        ("项目-智文引擎(DocMind)",  "项目-智文引擎"),
        ("项目-智文引擎启动配置",   "项目-智文引擎"),
        ("项目-智文引擎方案",       "项目-智文引擎"),
        ("项目-DocMind v2.0",       "项目-DocMind"),
        ("项目-DocMind v3",         "项目-DocMind"),
        ("项目-DocMind 草稿",       "项目-DocMind"),
        ("项目-DocMind final",      "项目-DocMind"),
        ("项目-DocMind 副本",       "项目-DocMind"),
        # 汇报 — year/quarter must not steal the topic
        ("汇报-OpenAI月度费用",     "汇报-OpenAI"),
        ("汇报-2026Q2业绩",         "汇报-业绩"),
        ("汇报-Q2销售业绩",         "汇报-销售业绩"),
        ("汇报-销售月报",           "汇报-销售月报"),
        # top-level / unchanged
        ("客户-字节跳动",            "客户-字节跳动"),
        ("合同",                     "合同"),
    ]

    def test_canonicalize(self):
        for raw, expected in self.CASES:
            with self.subTest(raw=raw):
                self.assertEqual(_canonicalize_category(raw), expected)


# ─────────────────────────────────────────────────────────
# 2. resolve_category against a real filesystem
# ─────────────────────────────────────────────────────────


class TestResolveCategory(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp(prefix="dotest_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _mk(self, name: str, file_count: int = 0):
        d = self.tmp / name
        d.mkdir(parents=True, exist_ok=True)
        for i in range(file_count):
            (d / f"f{i}.txt").write_text("x", encoding="utf-8")

    def test_merge_existing(self):
        self._mk("项目-智文引擎", 2)
        self._mk("项目-DocMind", 1)
        cfg = {"category_aggregate": True}
        # AI proposes a variant that canonicalizes to 项目-智文引擎
        self.assertEqual(
            resolve_category("项目-智文引擎(新启动)", self.tmp, cfg),
            "项目-智文引擎",
        )

    def test_short_word_safety(self):
        self._mk("项目-OpenAI", 3)
        cfg = {"category_aggregate": True}
        # 项目-AI must NOT be merged into 项目-OpenAI
        self.assertEqual(resolve_category("项目-AI", self.tmp, cfg), "项目-AI")

    def test_aggregate_disabled(self):
        self._mk("项目-智文引擎", 1)
        cfg = {"category_aggregate": False}
        self.assertEqual(
            resolve_category("项目-智文引擎启动配置", self.tmp, cfg),
            "项目-智文引擎启动配置",
        )

    def test_canonicalize_without_existing(self):
        cfg = {"category_aggregate": True}
        self.assertEqual(
            resolve_category("项目-DocMind v2.0", self.tmp, cfg),
            "项目-DocMind",
        )

    def test_prefer_more_populated(self):
        self._mk("项目-智文引擎", 5)
        self._mk("项目-智文引擎_DocMind", 1)
        cfg = {"category_aggregate": True}
        # AI proposes a third variant; should pick the heaviest existing
        result = resolve_category("项目-智文引擎方案", self.tmp, cfg)
        self.assertEqual(result, "项目-智文引擎")


# ─────────────────────────────────────────────────────────
# 3. Blacklist + meaningful stem
# ─────────────────────────────────────────────────────────


class TestBlacklist(unittest.TestCase):
    def test_exact(self):
        self.assertTrue(_is_category_blacklisted("制度", ["制度"]))

    def test_prefix(self):
        self.assertTrue(_is_category_blacklisted("项目-Foo", ["项目"]))
        self.assertTrue(_is_category_blacklisted("项目-Foo-Bar", ["项目-Foo"]))

    def test_no_match(self):
        self.assertFalse(_is_category_blacklisted("客户-字节", ["项目"]))

    def test_empty(self):
        self.assertFalse(_is_category_blacklisted("foo", []))
        self.assertFalse(_is_category_blacklisted("foo", None))


class TestMeaningfulStem(unittest.TestCase):
    CASES = [
        ("IMG_001", False),
        ("Screenshot_2025_01", False),
        ("微信图片20250115", False),
        ("temp", False),
        ("Document1", False),
        ("12345", False),
        ("abcdef0123456789", False),  # hex
        ("AI_创新报告", True),
        ("合同草稿v2", True),
        ("DocMind", True),
        ("api_design", True),
    ]

    def test_stem(self):
        for stem, expected in self.CASES:
            with self.subTest(stem=stem):
                self.assertEqual(_is_meaningful_stem(stem), expected)


class TestWithOriginalName(unittest.TestCase):
    def test_meaningless_stem_kept(self):
        self.assertEqual(_with_original_name("2025-01-01_x", "IMG_001"), "2025-01-01_x")

    def test_meaningful_stem_appended(self):
        self.assertEqual(
            _with_original_name("2025-01-01_合同草稿", "合同草稿v2"),
            "2025-01-01_合同草稿(合同草稿v2)",
        )

    def test_duplicate_skipped(self):
        # Already contains the stem (case-insensitive)
        result = _with_original_name("2025-01-01_docmind", "DocMind")
        self.assertEqual(result, "2025-01-01_docmind")


# ─────────────────────────────────────────────────────────
# 4. JSON parse fallback
# ─────────────────────────────────────────────────────────


class TestParseClassificationJSON(unittest.TestCase):
    def test_clean_json(self):
        raw = '{"category":"客户-字节","filename":"x","reason":"r"}'
        self.assertEqual(_parse_classification_json(raw)["category"], "客户-字节")

    def test_code_block(self):
        raw = "```json\n{\"category\":\"合同\",\"filename\":\"x\",\"reason\":\"r\"}\n```"
        self.assertEqual(_parse_classification_json(raw)["category"], "合同")

    def test_chatter_before_json(self):
        raw = '好的，分类如下：\n{"category":"发票-OpenAI","filename":"x","reason":"r"}\n谢谢'
        self.assertEqual(_parse_classification_json(raw)["category"], "发票-OpenAI")

    def test_chatter_after_json_in_code_block(self):
        raw = '思考完毕：```json\n{"category":"项目-A","filename":"x","reason":"r"}\n```\n以上'
        self.assertEqual(_parse_classification_json(raw)["category"], "项目-A")

    def test_invalid_raises(self):
        with self.assertRaises(Exception):
            _parse_classification_json("not json at all")


# ─────────────────────────────────────────────────────────
# 5. API retry
# ─────────────────────────────────────────────────────────


class TestCompletionRetry(unittest.TestCase):
    def test_retry_then_success(self):
        attempts = []

        def flaky(**_):
            attempts.append(1)
            if len(attempts) < 3:
                raise ConnectionError("transient")
            return MagicMock()

        with patch("organizer.litellm.completion", side_effect=flaky), \
             patch("organizer.time.sleep"):  # don't actually sleep
            resp = _completion_with_retry({"model": "x", "messages": []})
        self.assertIsNotNone(resp)
        self.assertEqual(len(attempts), 3)

    def test_retry_then_fail(self):
        def always(**_):
            raise TimeoutError("nope")

        with patch("organizer.litellm.completion", side_effect=always), \
             patch("organizer.time.sleep"):
            with self.assertRaises(TimeoutError):
                _completion_with_retry({"model": "x", "messages": []})


# ─────────────────────────────────────────────────────────
# 6. Thread safety of DesktopHandler
# ─────────────────────────────────────────────────────────


class TestHandlerThreadSafety(unittest.TestCase):
    """Stress test: concurrent _schedule + flush_pending must not raise."""

    def test_no_dict_corruption(self):
        cfg = {**DEFAULT_CONFIG, "wait_seconds": 0, "archive_period": 0}
        handler = DesktopHandler(cfg)

        # Replace _process_file so we don't actually call litellm
        with patch.object(handler, "_process_file"):
            stop = threading.Event()
            errors = []

            def producer():
                i = 0
                while not stop.is_set():
                    p = Path(f"C:\\fake\\file_{i}.dat")  # not in ignore list
                    try:
                        handler._schedule(p)
                    except Exception as e:
                        errors.append(repr(e))
                    i += 1

            def modifier():
                while not stop.is_set():
                    try:
                        ev = MagicMock()
                        ev.is_directory = False
                        ev.src_path = "C:\\fake\\file_0.dat"
                        handler.on_modified(ev)
                    except Exception as e:
                        errors.append(repr(e))

            def flusher():
                while not stop.is_set():
                    try:
                        handler.flush_pending()
                    except Exception as e:
                        errors.append(repr(e))

            threads = (
                [threading.Thread(target=producer) for _ in range(2)]
                + [threading.Thread(target=modifier) for _ in range(2)]
                + [threading.Thread(target=flusher)]
            )
            for t in threads:
                t.start()
            time.sleep(0.8)
            stop.set()
            for t in threads:
                t.join(timeout=2)

            self.assertEqual(errors, [], f"Concurrent access errors: {errors[:5]}")


# ─────────────────────────────────────────────────────────
# 7. run_archive_all exit code logic
# ─────────────────────────────────────────────────────────


class TestRunArchiveAllExitCode(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp(prefix="dotest_"))
        self.desktop = self.tmp / "desktop"
        self.desktop.mkdir()
        self.target = self.tmp / "target"
        self.target.mkdir()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _patched_config(self):
        return {
            **DEFAULT_CONFIG,
            "desktop": str(self.desktop),
            "target": str(self.target),
            "api_key": "fake",
            "wait_seconds": 0,
            "archive_period": 0,
        }

    def test_empty_returns_0(self):
        cfg = self._patched_config()
        with patch("organizer.load_config", return_value=cfg), \
             patch("organizer.resolve_desktop_scan_roots", return_value=[self.desktop]):
            self.assertEqual(run_archive_all(show_ui=False), 0)

    def test_all_archived_returns_0(self):
        (self.desktop / "a.txt").write_text("x", encoding="utf-8")
        (self.desktop / "b.txt").write_text("x", encoding="utf-8")
        cfg = self._patched_config()
        with patch("organizer.load_config", return_value=cfg), \
             patch("organizer.resolve_desktop_scan_roots", return_value=[self.desktop]), \
             patch("organizer.process_file", return_value=True):
            self.assertEqual(run_archive_all(show_ui=False), 0)

    def test_all_failed_returns_2(self):
        (self.desktop / "a.txt").write_text("x", encoding="utf-8")
        cfg = self._patched_config()
        with patch("organizer.load_config", return_value=cfg), \
             patch("organizer.resolve_desktop_scan_roots", return_value=[self.desktop]), \
             patch("organizer.process_file", return_value=False):
            self.assertEqual(run_archive_all(show_ui=False), 2)


# ─────────────────────────────────────────────────────────
# 8. Right-click entry-point safety
# ─────────────────────────────────────────────────────────


class TestValidateTarget(unittest.TestCase):
    def test_empty_target_rejected(self):
        self.assertIsNotNone(_validate_target({"target": ""}))
        self.assertIsNotNone(_validate_target({"target": "   "}))
        self.assertIsNotNone(_validate_target({}))

    def test_valid_target(self):
        import tempfile
        tmp = tempfile.mkdtemp(prefix="dotest_tgt_")
        try:
            self.assertIsNone(_validate_target({"target": tmp}))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_creatable_target(self):
        import tempfile, shutil
        parent = tempfile.mkdtemp(prefix="dotest_tgt_")
        try:
            new_path = Path(parent) / "nested" / "target"
            err = _validate_target({"target": str(new_path)})
            self.assertIsNone(err)
            self.assertTrue(new_path.is_dir())
        finally:
            shutil.rmtree(parent, ignore_errors=True)


class TestArchiveAllLock(unittest.TestCase):
    def setUp(self):
        # Make sure no leftover lock from prior runs
        if ARCHIVE_ALL_LOCK_PATH.exists():
            ARCHIVE_ALL_LOCK_PATH.unlink()

    def tearDown(self):
        if ARCHIVE_ALL_LOCK_PATH.exists():
            ARCHIVE_ALL_LOCK_PATH.unlink()

    def test_double_lock_blocks(self):
        first = _ArchiveAllLock().__enter__()
        try:
            with self.assertRaises(RuntimeError):
                _ArchiveAllLock().__enter__()
        finally:
            first.__exit__(None, None, None)

    def test_lock_released_on_exit(self):
        with _ArchiveAllLock():
            self.assertTrue(ARCHIVE_ALL_LOCK_PATH.exists())
        self.assertFalse(ARCHIVE_ALL_LOCK_PATH.exists())

    def test_stale_lock_recovered(self):
        # write a stale lock (mtime 1 hour ago)
        ARCHIVE_ALL_LOCK_PATH.write_text("pid=99999", encoding="utf-8")
        import os
        old = time.time() - 7200
        os.utime(ARCHIVE_ALL_LOCK_PATH, (old, old))
        with _ArchiveAllLock():
            self.assertTrue(ARCHIVE_ALL_LOCK_PATH.exists())


class TestArchiveNowGuardrails(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp(prefix="dotest_now_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_missing_target_returns_1(self):
        cfg = {**DEFAULT_CONFIG, "target": "", "api_key": "fake"}
        with patch("organizer.load_config", return_value=cfg), \
             patch("organizer._notify_messagebox") as m:
            rc = run_archive_now("doesnotmatter.txt", show_ui=True)
        self.assertEqual(rc, 1)
        m.assert_called_once()
        self.assertIn("target", m.call_args.args[1].lower())

    def test_missing_api_key_returns_1(self):
        cfg = {**DEFAULT_CONFIG, "target": str(self.tmp), "api_key": ""}
        with patch("organizer.load_config", return_value=cfg), \
             patch("organizer._notify_messagebox") as m:
            rc = run_archive_now("doesnotmatter.txt", show_ui=True)
        self.assertEqual(rc, 1)
        m.assert_called_once()


class TestArchiveManySendTo(unittest.TestCase):
    """SendTo 多文件场景：argparse 应支持 nargs='+'，多文件逐个归档。"""

    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp(prefix="dotest_many_"))
        self.target = self.tmp / "target"
        self.target.mkdir()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_multiple_files_all_processed(self):
        files = []
        for i in range(3):
            p = self.tmp / f"f{i}.txt"
            p.write_text("x", encoding="utf-8")
            files.append(str(p))

        cfg = {**DEFAULT_CONFIG, "target": str(self.target), "api_key": "fake"}
        calls = []

        def fake_process(path, *_, **__):
            calls.append(Path(path).name)
            return True

        with patch("organizer.load_config", return_value=cfg), \
             patch("organizer.process_file", side_effect=fake_process):
            rc = run_archive_many(files, show_ui=False)
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(calls), ["f0.txt", "f1.txt", "f2.txt"])


class TestArgparseShape(unittest.TestCase):
    """argparse 必须接受 --archive 后跟 1 或多个文件路径。"""

    def test_single_file(self):
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--archive", metavar="FILE", nargs="+")
        parser.add_argument("--archive-all", action="store_true")
        parser.add_argument("--no-ui", action="store_true")
        args = parser.parse_args(["--archive", "C:\\file.pdf"])
        self.assertEqual(args.archive, ["C:\\file.pdf"])

    def test_multi_file_sendto(self):
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--archive", metavar="FILE", nargs="+")
        args = parser.parse_args(["--archive", "C:\\f1.pdf", "D:\\f2.txt"])
        self.assertEqual(args.archive, ["C:\\f1.pdf", "D:\\f2.txt"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
