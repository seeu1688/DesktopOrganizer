"""
真实场景模拟：复现"目录细碎"问题，并验证现修复后能正确聚合。

模拟 12 个文件按时间陆续到达桌面，AI 用不同变体描述同一项目；
对比"无聚合"与"启用聚合"两种模式下最终的目录数量。
"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from organizer import DEFAULT_CONFIG, process_file  # noqa: E402


# AI 对同一批文件的回复（故意制造碎片）
AI_RESPONSES = [
    # (文件名, AI 返回的 category, AI 返回的 filename)
    ("智文引擎_启动.md",          "项目-智文引擎",            "2026-01-10_启动会议"),
    ("DocMind_PRD.docx",          "项目-DocMind",             "2026-01-12_产品需求"),
    ("智文引擎(DocMind)技术方案.pdf", "项目-智文引擎(DocMind)", "2026-01-13_技术方案"),
    ("智文引擎方案v2.pptx",       "项目-智文引擎方案",        "2026-01-14_产品方案"),
    ("智文引擎启动配置.json",     "项目-智文引擎启动配置",    "2026-01-15_启动配置"),
    ("DocMind v3.docx",           "项目-DocMind v3",          "2026-01-16_产品文档"),
    ("DocMind 草稿.md",           "项目-DocMind 草稿",        "2026-01-17_产品草稿"),
    ("OpenAI费用_2026Q1.xlsx",    "汇报-OpenAI费用2026Q1",    "2026-01-20_OpenAI费用"),
    ("OpenAI月度费用.xlsx",       "汇报-OpenAI月度费用",      "2026-01-25_OpenAI月度费用"),
    ("OpenAI使用分析.md",         "汇报-OpenAI使用分析",      "2026-01-28_OpenAI使用分析"),
    # 两份不相关的同前缀分类（不应误合并）
    ("项目AI白皮书.pdf",          "项目-AI",                  "2026-01-30_AI白皮书"),
    ("字节合同.pdf",              "客户-字节",                "2026-02-01_采购合同"),
]


class TestFragmentationE2E(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dotest_e2e_"))
        self.desktop = self.tmp / "desktop"
        self.desktop.mkdir()
        self.target = self.tmp / "target"
        self.target.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_with_responses(self, *, aggregate: bool) -> dict[str, list[str]]:
        cfg = {
            **DEFAULT_CONFIG,
            "desktop": str(self.desktop),
            "target": str(self.target),
            "api_key": "fake",
            "category_aggregate": aggregate,
        }

        responses = iter(AI_RESPONSES)

        def fake_completion(**_):
            _name, cat, fn = next(responses)
            mock = MagicMock()
            mock.choices = [MagicMock()]
            mock.choices[0].message.content = (
                f'{{"category":"{cat}","filename":"{fn}","reason":"test"}}'
            )
            return mock

        # 写入所有候选文件
        for name, _, _ in AI_RESPONSES:
            (self.desktop / name).write_text("dummy", encoding="utf-8")

        with patch("organizer.litellm.completion", side_effect=fake_completion):
            for name, _, _ in AI_RESPONSES:
                process_file(self.desktop / name, cfg, trigger="test")

        # 收集结果：每个分类目录下的文件名
        result: dict[str, list[str]] = {}
        for d in sorted(self.target.iterdir()):
            if d.is_dir():
                result[d.name] = sorted(p.name for p in d.iterdir() if p.is_file())
        return result

    def test_aggregation_collapses_fragments(self):
        """启用聚合后，智文引擎 6 个碎片应被合并到同一目录。"""
        result = self._run_with_responses(aggregate=True)

        # 关键断言：智文引擎相关文件不应被分散到多于 1 个目录
        zhiwen_dirs = [d for d in result if "智文引擎" in d or "DocMind" in d]
        # 项目-AI 不应被并入 OpenAI 或智文引擎
        self.assertIn("项目-AI", result, f"项目-AI 应保留为独立目录, got: {list(result)}")

        # 智文引擎 + DocMind 是同一项目的两个名字，合并后总目录数 <= 2
        # （不强制 == 1，因为 AI 给的 docmind 没有显式中文映射）
        self.assertLessEqual(
            len(zhiwen_dirs), 2,
            f"智文引擎/DocMind 应聚合到 <=2 个目录，得到 {len(zhiwen_dirs)}: {zhiwen_dirs}"
        )

        # 汇报-OpenAI 3 个变体（费用2026Q1 / 月度费用 / 使用分析）应被合并为 1 个
        openai_reports = [d for d in result if d.startswith("汇报-") and "OpenAI" in d]
        self.assertEqual(
            len(openai_reports), 1,
            f"汇报-OpenAI 应聚合为 1 个目录，得到 {len(openai_reports)}: {openai_reports}"
        )
        # 该目录应包含 3 份文件
        self.assertEqual(len(result[openai_reports[0]]), 3)

        # 客户-字节 独立
        self.assertIn("客户-字节", result)

        print("\n=== 启用聚合时的最终目录结构 ===")
        for d, files in result.items():
            print(f"  {d}/  ({len(files)} files)")
            for f in files:
                print(f"    - {f}")

    def test_without_aggregation_produces_fragments(self):
        """对照组：不启用聚合时确实会产生碎片，证明聚合修复有实际价值。"""
        result = self._run_with_responses(aggregate=False)
        # 12 个不同的 AI 回复应产生接近 12 个目录
        self.assertGreaterEqual(
            len(result), 10,
            f"未聚合时应保留大部分碎片，得到 {len(result)} 个: {list(result)}"
        )

    def test_short_word_not_merged_into_long(self):
        """关键回归：'项目-AI' 不会被并入 '项目-OpenAI' 或类似长名。"""
        result = self._run_with_responses(aggregate=True)
        self.assertIn(
            "项目-AI", result,
            "项目-AI 必须保留独立，不能被并入 项目-OpenAI/智文引擎"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
