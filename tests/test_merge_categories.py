"""
End-to-end test for merge_categories.py against a real tmp filesystem.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from merge_categories import merge_categories  # noqa: E402


def write(p: Path, content: str = "x") -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


class TestMergeCategories(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dotest_merge_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_canonicalize_drives_merge(self):
        """已存在'项目-DocMind' 和 '项目-DocMind v2.0' 必须能合并。"""
        write(self.tmp / "项目-DocMind" / "a.txt")
        write(self.tmp / "项目-DocMind v2.0" / "b.txt")
        stats = merge_categories(self.tmp, dry_run=False)
        self.assertEqual(stats["groups"], 1)
        self.assertEqual(stats["moved_files"], 1)
        self.assertEqual(stats["removed_dirs"], 1)
        # Only one dir survives
        survivors = sorted(d.name for d in self.tmp.iterdir() if d.is_dir())
        self.assertEqual(survivors, ["项目-DocMind"])
        # Both files present
        files = sorted(p.name for p in (self.tmp / "项目-DocMind").rglob("*") if p.is_file())
        self.assertEqual(files, ["a.txt", "b.txt"])

    def test_subdir_structure_preserved(self):
        """合并时源目录中的子目录层级要保留下来。"""
        write(self.tmp / "项目-智文引擎" / "main.txt")
        write(self.tmp / "项目-智文引擎方案" / "会议" / "0101.md")
        write(self.tmp / "项目-智文引擎方案" / "文档" / "PRD.docx")
        merge_categories(self.tmp, dry_run=False)
        keep = self.tmp / "项目-智文引擎"
        self.assertTrue((keep / "main.txt").exists())
        self.assertTrue((keep / "会议" / "0101.md").exists())
        self.assertTrue((keep / "文档" / "PRD.docx").exists())
        self.assertFalse((self.tmp / "项目-智文引擎方案").exists())

    def test_conflict_uses_source_tag(self):
        """同名冲突时用源类目名做去重后缀，比 _1 更可读。"""
        write(self.tmp / "项目-DocMind" / "PRD.md", "v1")
        write(self.tmp / "项目-DocMind 草稿" / "PRD.md", "draft")
        merge_categories(self.tmp, dry_run=False)
        keep = self.tmp / "项目-DocMind"
        files = sorted(p.name for p in keep.iterdir() if p.is_file())
        self.assertEqual(len(files), 2)
        self.assertIn("PRD.md", files)
        tagged = [f for f in files if "from_" in f]
        self.assertEqual(len(tagged), 1, f"expected one tagged file, got {files}")

    def test_dry_run_does_not_move(self):
        write(self.tmp / "项目-A" / "a.txt")
        write(self.tmp / "项目-A方案" / "b.txt")
        before = sorted(d.name for d in self.tmp.iterdir() if d.is_dir())
        stats = merge_categories(self.tmp, dry_run=True)
        after = sorted(d.name for d in self.tmp.iterdir() if d.is_dir())
        self.assertEqual(before, after)
        self.assertEqual(stats["groups"], 1)

    def test_unrelated_dirs_untouched(self):
        write(self.tmp / "客户-字节" / "a.txt")
        write(self.tmp / "客户-阿里" / "b.txt")
        stats = merge_categories(self.tmp, dry_run=False)
        self.assertEqual(stats["groups"], 0)
        self.assertEqual(stats["moved_files"], 0)
        survivors = sorted(d.name for d in self.tmp.iterdir() if d.is_dir())
        self.assertEqual(survivors, ["客户-字节", "客户-阿里"])

    def test_short_word_does_not_merge(self):
        """'项目-AI' 不应被并入 '项目-OpenAI'。"""
        write(self.tmp / "项目-AI" / "a.txt")
        write(self.tmp / "项目-OpenAI" / "b.txt")
        stats = merge_categories(self.tmp, dry_run=False)
        self.assertEqual(stats["groups"], 0)
        survivors = sorted(d.name for d in self.tmp.iterdir() if d.is_dir())
        self.assertEqual(survivors, ["项目-AI", "项目-OpenAI"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
