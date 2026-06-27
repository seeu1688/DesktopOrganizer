"""
桌面自动整理工具
监听桌面新文件 → AI 识别业务归属 → 重命名移入 SyncDesktop
支持任意 LiteLLM 兼容模型：Claude / GPT / Gemini / DeepSeek / Ollama 等
"""

import os
import sys
import json
import re
import time
import shutil
import base64
import difflib
import logging
import subprocess
import argparse
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
import litellm

TOOL_DIR = Path(__file__).parent
CONFIG_PATH = TOOL_DIR / "config.json"
EXAMPLE_CONFIG_PATH = TOOL_DIR / "config.example.json"
LOG_PATH = TOOL_DIR / "organizer.log"
ARCHIVE_HISTORY_PATH = TOOL_DIR / "archive_history.jsonl"
__version__ = "1.1.0"

DEFAULT_CONFIG = {
    "desktop": str(Path.home() / "Desktop"),
    "target": "",            # 必填：归档根目录
    "api_key": "",
    "api_base": "",          # Ollama 或自托管时填写，如 http://localhost:11434
    "model": "dashscope/qwen3.6-flash",
    "ignore_extensions": [".lnk", ".ini", ".tmp", ".db", ".url", ".crdownload", ".part", ".partial"],
    "ignore_names": ["desktop.ini", "Thumbs.db"],
    "wait_seconds": 5,
    "archive_period": 1,
    "archive_period_unit": "day",
    "unknown_folder": "_待分类",
    "category_blacklist": [],
    "category_aggregate": True,
}

_LOG_FMT = "%(asctime)s [%(levelname)s] %(message)s"
_LOG_MAX_BYTES = 5 * 1024 * 1024
_LOG_BACKUPS = 3

# 默认非 rotating：CLI 一次性命令（--archive / --archive-all）与 daemon 可能并发，
# RotatingFileHandler 在 Windows 上多进程 rename 会失败。daemon 会主动升级为 rotating。
logging.basicConfig(
    level=logging.INFO,
    format=_LOG_FMT,
    handlers=[
        logging.FileHandler(LOG_PATH, mode="a", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger(__name__)


def _enable_rotating_log():
    """daemon 启动后调用：换用 RotatingFileHandler，避免日志无限增长。"""
    root = logging.getLogger()
    rotating = RotatingFileHandler(
        LOG_PATH,
        maxBytes=_LOG_MAX_BYTES,
        backupCount=_LOG_BACKUPS,
        encoding="utf-8",
    )
    rotating.setFormatter(logging.Formatter(_LOG_FMT))
    # 移除既有 FileHandler，避免双写
    for h in list(root.handlers):
        if isinstance(h, logging.FileHandler) and not isinstance(h, RotatingFileHandler):
            root.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass
    root.addHandler(rotating)
for _noisy in ("LiteLLM", "httpx", "httpcore", "urllib3"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


# ── 进度界面（右键/批量归档时展示）────────────────────────

class ArchiveProgressUI:
    """轻量 tkinter 进度窗；pythonw 后台运行时也能让用户看到进展。"""

    def __init__(self, title: str = "DesktopOrganizer", width: int = 460, height: int = 168):
        self._ok = False
        self.root = None
        self._status = None
        self._detail = None
        self._bar = None
        self._bar_mode = "determinate"
        try:
            import tkinter as tk
            from tkinter import ttk

            self.root = tk.Tk()
            self.root.title(title)
            self.root.resizable(False, False)
            self.root.attributes("-topmost", True)
            self._center(width, height)

            pad = {"padx": 16, "pady": 6}
            self._status = tk.StringVar(value="准备中...")
            tk.Label(self.root, textvariable=self._status, anchor="w").pack(
                fill="x", **pad
            )

            self._bar = ttk.Progressbar(self.root, mode="determinate", maximum=100)
            self._bar.pack(fill="x", padx=16, pady=(0, 4))

            self._detail = tk.StringVar(value="")
            tk.Label(
                self.root,
                textvariable=self._detail,
                anchor="w",
                fg="#555555",
                wraplength=width - 32,
                justify="left",
            ).pack(fill="x", **pad)

            self._btn_frame = tk.Frame(self.root)
            self._btn_frame.pack(fill="x", padx=16, pady=(0, 12))
            self.root.update_idletasks()
            self.root.update()
            self._ok = True
        except Exception as e:
            log.warning(f"进度界面不可用，将仅写入日志 | {e}")

    @property
    def enabled(self) -> bool:
        return self._ok

    def _center(self, width: int, height: int):
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - width) // 2)
        y = max(0, (sh - height) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _refresh(self):
        if self._ok:
            self.root.update_idletasks()
            self.root.update()

    def set_indeterminate(self, message: str, detail: str = ""):
        if not self._ok:
            return
        self._bar_mode = "indeterminate"
        self._bar.config(mode="indeterminate")
        self._bar.start(12)
        self._status.set(message)
        self._detail.set(detail)
        self._refresh()

    def set_progress(self, current: int, total: int, message: str, detail: str = ""):
        if not self._ok:
            return
        if self._bar_mode != "determinate":
            self._bar.stop()
            self._bar_mode = "determinate"
            self._bar.config(mode="determinate", maximum=max(total, 1))
        pct = 0 if total <= 0 else int(current / total * 100)
        self._bar["value"] = pct
        self._status.set(message)
        self._detail.set(detail)
        self._refresh()

    def show_done(
        self,
        summary: str,
        detail: str = "",
        auto_close_ms: int = 8000,
        log_hint: bool = True,
    ):
        if not self._ok:
            _notify_messagebox(summary, detail)
            return
        if self._bar_mode == "indeterminate":
            self._bar.stop()
        self._bar.config(mode="determinate", maximum=100)
        self._bar["value"] = 100
        self._status.set(summary)
        hint = f"详情见 {LOG_PATH.name}" if log_hint else ""
        self._detail.set("\n".join(x for x in (detail, hint) if x))

        import tkinter as tk

        for w in self._btn_frame.winfo_children():
            w.destroy()
        tk.Button(
            self._btn_frame,
            text="查看日志",
            command=lambda: os.startfile(str(LOG_PATH)),
        ).pack(side="left")
        tk.Button(self._btn_frame, text="关闭", command=self.close).pack(
            side="right"
        )
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._refresh()
        if auto_close_ms > 0:
            self.root.after(auto_close_ms, self.close)

    def wait_until_closed(self):
        """保持进程存活，直到用户关闭进度窗或自动关闭。"""
        if self._ok:
            try:
                self.root.mainloop()
            except Exception:
                pass

    def close(self):
        if not self._ok:
            return
        try:
            if self.root.winfo_exists():
                if self._bar_mode == "indeterminate":
                    self._bar.stop()
                self.root.quit()
                self.root.destroy()
        except Exception:
            pass
        self._ok = False


def _notify_messagebox(title: str, message: str):
    """进度窗不可用时的兜底提示（完成/错误）。"""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, title, 0x40)
    except Exception:
        log.info(f"{title} | {message}")


def _file_size(path: Path) -> str:
    try:
        n = path.stat().st_size
        if n >= 1024 * 1024:
            return f"{n / 1024 / 1024:.2f} MB"
        if n >= 1024:
            return f"{n / 1024:.1f} KB"
        return f"{n} B"
    except OSError:
        return "unknown"


def _mask_key(key: str) -> str:
    if not key:
        return "(empty)"
    if len(key) <= 8:
        return "***"
    return f"{key[:4]}...{key[-4:]}"


def _fmt_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _archive_seconds(config: dict) -> float:
    """归档期秒数；period=0 表示写入完成后立即归档。"""
    period = config.get("archive_period", 0)
    try:
        period = float(period)
    except (TypeError, ValueError):
        period = 0
    if period <= 0:
        return 0

    unit = str(config.get("archive_period_unit", "day")).lower().strip()
    if unit in ("hour", "hours", "h", "小时"):
        return period * 3600
    if unit in ("day", "days", "d", "天"):
        return period * 86400
    log.warning(f"未知 archive_period_unit={unit!r}，按天计算")
    return period * 86400


def _archive_period_label(config: dict) -> str:
    try:
        period = float(config.get("archive_period", 0))
    except (TypeError, ValueError):
        period = 0
    if period <= 0:
        return "无（写入后立即归档）"
    unit = str(config.get("archive_period_unit", "day")).lower().strip()
    unit_cn = "小时" if unit in ("hour", "hours", "h", "小时") else "天"
    p_display = int(period) if period == int(period) else period
    return f"{p_display} {unit_cn}"


# ── 文本提取 ──────────────────────────────────────────────

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff"}

def extract_text(filepath: Path) -> str | None:
    """从文件提取文本内容；图片返回 None（走 vision 接口）。"""
    ext = filepath.suffix.lower()
    if ext in IMAGE_EXTS:
        return None

    try:
        if ext == ".pdf":
            import pdfplumber
            with pdfplumber.open(filepath) as pdf:
                pages_text = [p.extract_text() or "" for p in pdf.pages[:4]]
            return "\n".join(pages_text)[:4000] or None

        if ext == ".docx":
            from docx import Document
            doc = Document(filepath)
            return "\n".join(p.text for p in doc.paragraphs[:60])[:3000] or None

        if ext in {".xlsx", ".xls"}:
            import openpyxl
            wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
            ws = wb.active
            rows = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= 25:
                    break
                rows.append("  ".join(str(c) for c in row if c is not None))
            return "\n".join(rows)[:2000] or None

        if ext in {".txt", ".md", ".csv", ".log", ".json"}:
            text = filepath.read_text(encoding="utf-8", errors="ignore")[:3000]
            if text:
                log.info(f"内容提取 | file={filepath.name} | type=text | chars={len(text)}")
            return text or None

        if ext == ".zip":
            import zipfile
            with zipfile.ZipFile(filepath) as zf:
                names = zf.namelist()[:30]
            return "压缩包内容：\n" + "\n".join(names)

    except Exception as e:
        log.warning(f"内容提取失败 | file={filepath.name} path={filepath} | {e}")

    log.info(f"内容提取 | file={filepath.name} | 无可用文本，将仅凭文件名分类")
    return None  # 仅凭文件名判断


# ── Claude 分类 ──────────────────────────────────────────

SYSTEM_PROMPT = """你是企业文件整理助手。分析文件内容，识别业务归属，返回 JSON（仅 JSON，不加其他文字）：
{
  "category": "业务分类",
  "filename": "描述性文件名（不含扩展名）",
  "reason": "判断依据"
}

category 规则（优先级从高到低）：
1. 能识别客户/甲方 → "客户-XX公司" 或 "客户-XX"
2. 能识别项目 → "项目-XX"
3. 售前/投标/可研/解决方案（面向客户，非内部研究） → "方案-XX"
4. 需求/PRD/用户故事/变更单 → "需求-XX"（若明确属于某项目且为交付物，仍可用项目-XX）
5. 报销相关（出差/餐饮/采购/交通） → "报销-XX类型"
6. 合同/协议 → "合同"
7. 发票/收据 → "发票-销售方"（必须标注销售方公司/商户名，如 "发票-OpenAI"、"发票-滴滴"）
8. 简历/JD/面试相关 → "招聘"（不进人事）
9. 绩效/OKR/考勤/组织架构/员工手册/培训 → "人事-XX"（不含招聘）
10. 公司内部规章/SOP/流程模板 → "制度" 或 "制度-XX"（非对外合同）
11. 程序/软件（.exe/.msi/.bat/.ps1/.py/.js 等可执行或源码、安装包、软件配置） → "程序" 或 "程序-XX说明"
12. 研究报告/论文/调研/白皮书/行业分析（非方案、非项目交付） → "研究" 或 "研究-XX主题"
13. AI 提示词/Prompt 模板/系统指令 → "提示词" 或 "提示词-XX用途"
14. UI 稿/原型/Figma 导出/架构图（非临时 Bug 截图） → "设计-XX"
15. 周报/月报/经营分析/对内汇报 → "汇报-XX"
16. 会议纪要/议程/会议录音转写/会议导出 → "会议-XX"
17. 截图/界面图 → "截图-XX说明"
18. 完全无法判断 → "_待分类"

category 聚合规则（非常重要）：
- 同一客户/项目/主题只对应一个目录，禁止因文件名细节新建近似目录
- 后缀用最短可识别名称：如 "项目-智文引擎"，不要 "项目-智文引擎(DocMind)" 或 "项目-智文引擎启动配置"
- 同一项目的 PRD/方案/汇报/会议材料 → 优先归入已有 "项目-XX"，不要另建 "需求-XX"/"汇报-XX"
- 同一主题的汇报/分析（如 OpenAI 费用）→ 统一 "汇报-OpenAI"，不要按「月度/费用/消费」拆多个目录
- 英文大小写、空格/下划线/连字符视为相同：BMS AI Roleplay = BMS_AI_Roleplay
- 若用户消息中列出「已有分类目录」，必须优先从中选择最匹配的一项，原样复用

filename 规则：
- 格式：YYYY-MM-DD_核心描述（用文件内包含的日期，否则用今天）
- 简洁有信息量，包含客户名/项目名/金额等关键要素
- 发票/收据：文件名必须含销售方名称，格式 YYYY-MM-DD_销售方_摘要_金额（如 2025-03-15_OpenAI_API订阅_20美元、2025-03-15_滴滴_交通128元）
- 原文件名有含义时（如 AI_innovation、合同草稿_v2，非 IMG_001、微信图片等随机名），须在 filename 末尾以括号保留原名（不含扩展名），如 2024-11-06_AI创新报告(AI_innovation)
- 无含义的随机文件名可省略括号
- 禁用特殊字符：\\ / : * ? " < > |"""


def _sanitize(name: str) -> str:
    for ch in r'\/:*?"<>|':
        name = name.replace(ch, "_")
    return name.strip()


_AGGREGATE_PREFIXES = frozenset({"项目", "需求", "方案", "汇报", "会议", "设计", "客户"})


def _normalize_entity(name: str) -> str:
    """归一化 category 后缀，便于判断是否为同一项目/主题。"""
    s = re.sub(r"[（(][^）)]*[）)]", "", name)
    s = s.lower()
    s = re.sub(r"[\s_\-·.]+", "", s)
    return s


def _category_parts(category: str) -> tuple[str, str]:
    if "-" in category:
        prefix, suffix = category.split("-", 1)
        return prefix.strip(), suffix.strip()
    return category.strip(), ""


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _is_cjk(s: str) -> bool:
    return bool(_CJK_RE.search(s))


def _entities_similar(a: str, b: str) -> bool:
    """
    \u5224\u65ad\u4e24\u4e2a\u5f52\u4e00\u5316\u540e\u7684\u5b9e\u4f53\u540d\u662f\u5426\u6307\u5411\u540c\u4e00\u9879\u76ee/\u4e3b\u9898\u3002
    \u8bbe\u8ba1\u76ee\u6807\uff1a\u504f\u53ec\u56de\u4f46\u907f\u514d\u77ed\u8bcd\u8bef\u5408\uff08AI/OpenAI\u3001CRM/eCRM\u3001\u5408\u540c/\u5408\u540c\u6a21\u677f \u4e2d\u53ea\u5141\u8bb8"\u77ed\u8bcd\u5728\u957f\u8bcd\u5f00\u5934"\u7684\u7cbe\u70bc\uff09\u3002
    """
    if not a and not b:
        return True
    if not a or not b:
        return False
    if a == b:
        return True

    # 1) \u524d\u7f00\u5305\u542b\uff1a\u77ed\u4e32\u5b8c\u6574\u51fa\u73b0\u5728\u957f\u4e32\u5f00\u5934 \u2192 \u89c6\u4e3a\u540c\u4e3b\u9898\u7684\u7cbe\u70bc/\u8865\u5145
    #    \uff08\u4e2d\u95f4\u51fa\u73b0\u4e0d\u7b97\uff0c\u907f\u514d ai\u2282openai \u8fd9\u7c7b\u8bef\u5408\uff09
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if long_.startswith(short):
        if _is_cjk(short):
            if len(short) >= 2:
                return True
        else:
            if len(short) >= 3:
                return True

    # 2) \u82f1\u6587/\u6570\u5b57 token \u91cd\u53e0\uff08\u6700\u5c11 4 \u5b57\u7b26\uff0c\u8fc7\u6ee4 ai/api/db \u7b49\u901a\u7528\u7f29\u5199\uff09
    en_a = set(re.findall(r"[a-z0-9]{4,}", a))
    en_b = set(re.findall(r"[a-z0-9]{4,}", b))
    if en_a & en_b:
        return True
    # \u957f token \u5728\u53e6\u4e00\u4e32\u4e2d\u51fa\u73b0\u4e5f\u7b97\u540c\u4e3b\u9898
    for tok in en_a:
        if len(tok) >= 6 and tok in b:
            return True
    for tok in en_b:
        if len(tok) >= 6 and tok in a:
            return True

    # 3) \u4e2d\u6587 token\uff1a>=3 \u5b57\u4ea4\u96c6 / \u957f\u4e32\u5305\u542b
    cn_a = set(re.findall(r"[\u4e00-\u9fff]{2,}", a))
    cn_b = set(re.findall(r"[\u4e00-\u9fff]{2,}", b))
    if cn_a & cn_b:
        return True
    for ca in cn_a:
        for cb in cn_b:
            if len(ca) >= 3 and ca in cb:
                return True
            if len(cb) >= 3 and cb in ca:
                return True

    # 4) \u7eaf\u4e2d\u6587\u77ed\u4e32\uff08\u65e0\u82f1\u6587 token\uff09\u8d70\u76f8\u4f3c\u5ea6\u515c\u5e95
    if not en_a and not en_b:
        return difflib.SequenceMatcher(None, a, b).ratio() >= 0.78
    return False


def _prefixes_mergeable(ai: str, ex: str) -> bool:
    if ai == ex:
        return True
    project_like = {"项目", "需求", "方案", "设计", "会议"}
    if ai in project_like and ex in project_like:
        return True
    if ai == "汇报" and ex == "汇报":
        return True
    if ai == "客户" and ex == "客户":
        return True
    return False



_VERSION_RE = re.compile(r"[\s_\-]*v\d+(?:\.\d+)*\s*$", re.I)
_FINAL_RE = re.compile(r"[\s_\-]*(?:final|终稿|定稿|草稿|draft|copy|副本)\s*$", re.I)
# 年/季度/月份等时间噪声（不带 ，因为 "2026Q2" 中数字与字母都属 \w）
_DATE_NOISE_RE = re.compile(r"(?:20\d{2}年?|Q[1-4]|[一二三四]季度|\d{1,2}月)", re.I)


def _canonicalize_category(category: str) -> str:
    """剥离括号注释/版本号/草稿/年份季度等噪声，使近似目录名归一化。"""
    prefix, suffix = _category_parts(category)
    if not suffix:
        return _sanitize(prefix)
    # 1) 剥括号内容: "智文引擎(DocMind)" -> "智文引擎"
    suffix = re.sub(r"[（(][^）)]*[）)]", "", suffix).strip()
    # 2) 反复剥版本号 / 草稿 / final / 副本（末尾），处理 "v2 草稿" 这类叠加
    prev = None
    while prev != suffix:
        prev = suffix
        suffix = _VERSION_RE.sub("", suffix).strip()
        suffix = _FINAL_RE.sub("", suffix).strip()

    if prefix in {"需求", "项目", "方案", "会议", "设计"}:
        suffix = re.sub(
            r"(启动配置|配置文件|说明文档|文档|材料|资料|方案|报告|总结)$",
            "",
            suffix,
        ).strip("-_ ")
    if prefix == "汇报":
        # 先剥年份/季度/月份噪声，再提取主题
        suffix = _DATE_NOISE_RE.sub("", suffix).strip("-_ ")
        en = re.search(r"[A-Za-z][A-Za-z0-9]+", suffix)
        if en:
            suffix = en.group(0)
        else:
            cn = re.search(r"[一-鿿]{2,}", suffix)
            suffix = cn.group(0) if cn else suffix
    return _sanitize(f"{prefix}-{suffix}" if suffix else prefix)


def _list_existing_categories(target_root: Path) -> list[str]:
    if not target_root.is_dir():
        return []
    return sorted(d.name for d in target_root.iterdir() if d.is_dir())


def _folder_file_count(target_root: Path, folder_name: str) -> int:
    folder = target_root / folder_name
    if not folder.is_dir():
        return 0
    try:
        return sum(1 for p in folder.rglob("*") if p.is_file())
    except OSError:
        return 0


def _pick_best_category(candidates: list[str], target_root: Path) -> str:
    def rank(name: str):
        prefix, _ = _category_parts(name)
        prefix_rank = 0 if prefix == "项目" else (1 if prefix in _AGGREGATE_PREFIXES else 2)
        # 偏好已是规范名的目录（"项目-X" 优于 "项目-X方案"/"项目-X v2"）
        canon_rank = 0 if name == _canonicalize_category(name) else 1
        return (prefix_rank, canon_rank, -_folder_file_count(target_root, name), len(name))

    return min(candidates, key=rank)


def resolve_category(category: str, target_root: Path, config: dict) -> str:
    """将 AI 返回的 category 聚合到已有目录，避免同项目碎片化。"""
    if not config.get("category_aggregate", True):
        return category

    category = _canonicalize_category(category)
    existing = _list_existing_categories(target_root)
    if not existing:
        return category

    ai_prefix, ai_suffix = _category_parts(category)
    ai_sig = _normalize_entity(ai_suffix)

    matches: list[str] = []
    for name in existing:
        ex_prefix, ex_suffix = _category_parts(name)
        ex_sig = _normalize_entity(ex_suffix)
        if not _prefixes_mergeable(ai_prefix, ex_prefix):
            continue
        if _entities_similar(ai_sig, ex_sig):
            matches.append(name)

    if not matches:
        return category

    best = _pick_best_category(matches, target_root)
    if best != category:
        log.info(f"分类聚合 | ai={category} | resolved={best}")
    return best


_GENERIC_STEM = re.compile(
    r"^(IMG[_\-]?\d+|DSC\d+|P\d{7,}|"
    r"微信图片[_\-\d]*|屏幕截图[_\-\d\s]*|Screenshot[_\-\d\s]*|"
    r"未命名|新建\s*(文本文档|文档)?|Document\d*|temp|tmp|\d+)$",
    re.I,
)


def _is_meaningful_stem(stem: str) -> bool:
    """原文件名是否有保留价值（非相机/系统默认随机名）。"""
    s = stem.strip()
    if len(s) < 2 or _GENERIC_STEM.match(s):
        return False
    if re.fullmatch(r"[a-f0-9]{8,}", s, re.I):
        return False
    if re.search(r"[\u4e00-\u9fff]", s):
        return True
    if re.search(r"[a-zA-Z]{3,}", s):
        return True
    return False


def _with_original_name(filename: str, stem: str) -> str:
    """有含义的原文件名追加到括号内。"""
    if not _is_meaningful_stem(stem):
        return filename
    tag = _sanitize(stem)
    if not tag or f"({tag})" in filename or tag.lower() in filename.lower():
        return filename
    return f"{filename}({tag})"


def classify(filepath: Path, config: dict) -> tuple[str, str, str]:
    """返回 (category, new_filename_without_ext, reason)，失败时归入 _待分类。"""
    today = datetime.now().strftime("%Y-%m-%d")
    ext = filepath.suffix.lower()
    fallback = (config["unknown_folder"], f"{today}_{filepath.stem}")

    log.info(
        f"开始分类 | file={filepath.name} | path={filepath} | "
        f"size={_file_size(filepath)} | ext={ext or '(none)'}"
    )

    # 构造 messages（OpenAI 格式，LiteLLM 自动转换给各家提供商）
    system = SYSTEM_PROMPT + f"\n\n今天：{today}"
    target_root = Path(config["target"])
    existing = _list_existing_categories(target_root)
    if existing:
        preview = existing[:80]
        system += (
            "\n\n已有分类目录（同项目/同主题必须优先复用，禁止新建近似目录）：\n"
            + "\n".join(f"- {name}" for name in preview)
        )
        if len(existing) > len(preview):
            system += f"\n... 共 {len(existing)} 个目录"
    messages = [{"role": "system", "content": system}]

    if ext in IMAGE_EXTS:
        media_map = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".gif": "image/gif", ".bmp": "image/bmp", ".webp": "image/webp",
            ".tiff": "image/tiff",
        }
        media_type = media_map.get(ext, "image/png")
        raw_bytes = filepath.read_bytes()
        img_b64 = base64.standard_b64encode(raw_bytes).decode()
        log.info(f"AI 输入 | mode=vision | media={media_type} | bytes={len(raw_bytes)}")
        messages.append({
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{img_b64}"}},
                {"type": "text", "text": f"文件名：{filepath.name}"},
            ],
        })
    else:
        text = extract_text(filepath)
        if text:
            log.info(f"AI 输入 | mode=text | chars={len(text)} | preview={text[:120]!r}")
        else:
            log.info(f"AI 输入 | mode=filename_only | name={filepath.name}")
        user_content = (
            f"文件名：{filepath.name}\n\n内容（节选）：\n{text}"
            if text
            else f"文件名：{filepath.name}\n（无法提取内容）"
        )
        messages.append({"role": "user", "content": user_content})

    try:
        kwargs: dict = {
            "model": config["model"],
            "messages": messages,
            "max_tokens": 600,
        }
        if config.get("api_key"):
            kwargs["api_key"] = config["api_key"]
        if config.get("api_base"):
            kwargs["api_base"] = config["api_base"]

        log.info(
            f"AI 请求 | model={config['model']} | api_base={config.get('api_base') or '(default)'} | "
            f"api_key={_mask_key(config.get('api_key', ''))}"
        )
        t0 = time.time()
        resp = _completion_with_retry(kwargs)
        elapsed = time.time() - t0

        raw = resp.choices[0].message.content.strip()
        log.info(f"AI 响应 | elapsed={elapsed:.1f}s | raw={raw!r}")

        result = _parse_classification_json(raw)
        category = _sanitize(result.get("category") or config["unknown_folder"])
        category = resolve_category(category, target_root, config)
        filename = _sanitize(result.get("filename") or f"{today}_{filepath.stem}")
        filename = _with_original_name(filename, filepath.stem)
        reason = result.get("reason", "")
        log.info(
            f"分类结果 | src={filepath.name} | category={category} | "
            f"new_name={filename}{ext} | reason={reason}"
        )
        return category, filename, reason

    except Exception:
        log.exception(f"分类失败 | file={filepath.name} | path={filepath} | fallback={fallback}")
        fb_cat, fb_name = fallback
        return fb_cat, _with_original_name(fb_name, filepath.stem), "分类失败，使用兜底"


def _completion_with_retry(kwargs: dict, *, max_retries: int = 3):
    """litellm.completion 带指数退避重试，覆盖瞬时网络/限流错误。"""
    last_exc: Exception | None = None
    for attempt in range(max_retries):
        try:
            return litellm.completion(**kwargs)
        except Exception as e:
            last_exc = e
            if attempt == max_retries - 1:
                break
            wait = 2 ** attempt   # 1s, 2s, 4s
            log.warning(
                f"AI 请求失败，{wait}s 后重试 | 第{attempt + 1}/{max_retries}次 | {type(e).__name__}: {e}"
            )
            time.sleep(wait)
    assert last_exc is not None
    raise last_exc


_JSON_OBJECT_RE = re.compile(r"\{[\s\S]*\}")


def _parse_classification_json(raw: str) -> dict:
    """容忍模型输出含代码块/前后说明文字时的 JSON 提取。"""
    candidates: list[str] = []
    # 1) 代码块
    if "```" in raw:
        try:
            block = raw.split("```")[1]
            block = block.removeprefix("json").removeprefix("JSON").strip()
            candidates.append(block)
        except IndexError:
            pass
    # 2) 原始字符串
    candidates.append(raw)
    # 3) 最大 {...} 块
    m = _JSON_OBJECT_RE.search(raw)
    if m:
        candidates.append(m.group(0))

    last_err: Exception | None = None
    for c in candidates:
        try:
            return json.loads(c)
        except json.JSONDecodeError as e:
            last_err = e
            continue
    raise last_err if last_err else ValueError("empty response")


# ── 文件移动 / 归档记录 ───────────────────────────────────

def _is_category_blacklisted(category: str, blacklist: list) -> bool:
    for entry in blacklist or []:
        e = str(entry).strip()
        if not e:
            continue
        if category == e or category.startswith(e + "-"):
            return True
    return False


def log_archive_record(
    *,
    status: str,
    trigger: str,
    original_name: str,
    original_path: str,
    category: str = "",
    new_name: str = "",
    dest_path: str = "",
    dest_dir: str = "",
    reason: str = "",
):
    """写入 archive_history.jsonl，便于按原文件名/时间/目录检索。"""
    now = datetime.now()
    record = {
        "time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "status": status,
        "trigger": trigger,
        "original_name": original_name,
        "original_path": original_path,
        "category": category,
        "new_name": new_name,
        "dest_path": dest_path,
        "dest_dir": dest_dir,
        "reason": reason,
    }
    try:
        with open(ARCHIVE_HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as e:
        log.error(f"归档历史写入失败 | {ARCHIVE_HISTORY_PATH} | {e}")

    if status == "archived":
        log.info(
            f"[归档记录] {now.strftime('%Y-%m-%d %H:%M:%S')} | "
            f"原文件={original_name} | 分类={category} | "
            f"新文件={new_name} | 目标目录={dest_dir} | 完整路径={dest_path} | 触发={trigger}"
        )
    elif status == "skipped_blacklist":
        log.info(
            f"[归档跳过] {now.strftime('%Y-%m-%d %H:%M:%S')} | "
            f"原文件={original_name} | 分类={category} | 原因=分类黑名单 | 触发={trigger}"
        )


def should_ignore_file(path: Path, config: dict) -> str | None:
    if path.suffix.lower() in config["ignore_extensions"]:
        return f"扩展名 {path.suffix.lower()}"
    if path.name in config["ignore_names"]:
        return "系统文件"
    if path.name.startswith("~$"):
        return "Office 临时文件"
    return None


def _path_key(path: Path) -> str:
    try:
        return str(path.resolve()).casefold()
    except OSError:
        return str(path).casefold()


def _get_windows_desktop_directory() -> Path | None:
    """Windows 已知文件夹 API 返回用户实际桌面路径（含 OneDrive 重定向）。"""
    try:
        import ctypes
        from ctypes import wintypes

        CSIDL_DESKTOPDIRECTORY = 0x10
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        hr = ctypes.windll.shell32.SHGetFolderPathW(
            None, CSIDL_DESKTOPDIRECTORY, None, 0, buf
        )
        if hr == 0 and buf.value:
            return Path(buf.value)
    except Exception:
        pass
    return None


def _dir_has_entries(path: Path) -> bool:
    try:
        with os.scandir(path) as it:
            return next(it, None) is not None
    except OSError:
        return False


def resolve_desktop_scan_roots(config: dict) -> list[Path]:
    """
    返回批量扫描用的桌面根目录列表（去重）。
    覆盖：config 指定路径、系统实际桌面、OneDrive 重定向后残留的旧 Desktop。
    """
    roots: list[Path] = []
    seen: set[str] = set()

    def add_root(path: Path, reason: str):
        if not path.is_dir():
            return
        key = _path_key(path)
        if key in seen:
            return
        seen.add(key)
        roots.append(path.resolve())
        log.info(f"扫描根目录 | path={path} | reason={reason}")

    configured = Path(config["desktop"]).expanduser()
    try:
        add_root(configured, "config.json")
    except OSError as e:
        log.warning(f"配置的 desktop 不可用 | path={configured} | {e}")

    system = _get_windows_desktop_directory()
    if system:
        cfg_key = _path_key(configured) if configured.is_dir() else ""
        sys_key = _path_key(system)
        if cfg_key and cfg_key != sys_key:
            log.warning(
                f"desktop 配置与系统桌面不一致 | config={configured} | system={system}"
            )
        add_root(system, "系统桌面")

    legacy = Path.home() / "Desktop"
    if legacy.is_dir():
        leg_key = _path_key(legacy)
        if leg_key not in seen and _dir_has_entries(legacy):
            add_root(legacy, "旧版 Desktop 目录仍有内容")

    return roots


def _iter_files_under(root: Path):
    """递归遍历 root 下所有普通文件；单目录权限错误不中断整体扫描。"""
    if not root.is_dir():
        return
    stack = [root.resolve()]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_file(follow_symlinks=False):
                            yield Path(entry.path)
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                    except OSError as e:
                        log.warning(f"扫描跳过 | path={entry.path} | {e}")
        except OSError as e:
            log.warning(f"扫描跳过目录 | path={current} | {e}")


def scan_desktop_files(
    config: dict, roots: list[Path] | None = None
) -> tuple[list[Path], dict]:
    """
    递归扫描所有桌面根目录下的文件。
    返回 (待处理列表, 统计信息)。
    """
    stats = {
        "roots": 0,
        "root_paths": [],
        "files_seen": 0,
        "ignored": 0,
        "top_level": 0,
        "in_subdirs": 0,
    }
    candidates: list[Path] = []
    seen_files: set[str] = set()
    if roots is None:
        roots = resolve_desktop_scan_roots(config)
    stats["roots"] = len(roots)
    stats["root_paths"] = [str(r) for r in roots]

    for root in roots:
        root_key = _path_key(root)
        for path in _iter_files_under(root):
            stats["files_seen"] += 1
            try:
                file_key = _path_key(path)
            except OSError:
                continue
            if file_key in seen_files:
                continue
            seen_files.add(file_key)

            if _path_key(path.parent) == root_key:
                stats["top_level"] += 1
            else:
                stats["in_subdirs"] += 1

            if reason := should_ignore_file(path, config):
                stats["ignored"] += 1
                log.debug(f"扫描忽略 | file={path.name} | reason={reason}")
                continue
            candidates.append(path)

    candidates.sort(key=lambda p: str(p).lower())
    return candidates, stats


def _list_desktop_candidates(desktop: Path, config: dict) -> list[Path]:
    """兼容旧调用；请优先使用 scan_desktop_files。"""
    candidates, _ = scan_desktop_files(config)
    return candidates


def move_file(filepath: Path, category: str, new_name: str, target_root: Path) -> Path:
    src = filepath.resolve()
    size = _file_size(filepath)
    dest_dir = target_root / category
    dest_dir.mkdir(parents=True, exist_ok=True)

    dest = dest_dir / f"{new_name}{filepath.suffix.lower()}"
    n = 1
    while dest.exists():
        dest = dest_dir / f"{new_name}_{n}{filepath.suffix.lower()}"
        n += 1

    log.info(f"开始移动 | src={src} | dest={dest} | size={size}")
    shutil.move(str(filepath), str(dest))
    log.info(f"移动完成 | rel={dest.relative_to(target_root)} | full={dest}")
    return dest


def process_file(path: Path, config: dict, trigger: str = "auto") -> bool:
    """分类并归档；黑名单分类不移动。返回是否已成功移动。"""
    original_name = path.name
    original_path = str(path.resolve())

    if reason := should_ignore_file(path, config):
        log.info(f"已忽略 | file={original_name} | path={path} | reason={reason}")
        return False

    if not path.exists():
        log.warning(f"处理跳过 | path={original_path} | reason=文件已不存在")
        return False
    if not path.is_file():
        log.warning(f"处理跳过 | path={original_path} | reason=非普通文件")
        return False

    log.info(
        f"开始处理 | file={original_name} | path={path} | trigger={trigger}"
    )

    try:
        category, new_name, reason = classify(path, config)
        blacklist = config.get("category_blacklist") or []
        if _is_category_blacklisted(category, blacklist):
            log_archive_record(
                status="skipped_blacklist",
                trigger=trigger,
                original_name=original_name,
                original_path=original_path,
                category=category,
                reason=f"分类在黑名单: {blacklist}",
            )
            return False

        target = Path(config["target"])
        dest = move_file(path, category, new_name, target)
        new_filename = dest.name
        log.info(f"处理完成 | file={original_name} | category={category} | dest={dest}")
        log_archive_record(
            status="archived",
            trigger=trigger,
            original_name=original_name,
            original_path=original_path,
            category=category,
            new_name=new_filename,
            dest_path=str(dest),
            dest_dir=str(dest.parent),
            reason=reason,
        )
        return True
    except Exception:
        log.exception(f"处理失败 | file={original_name} | path={path}")
        return False


# ── 桌面快捷方式 ─────────────────────────────────────────

def create_folder_shortcut(target: str, link_path: str):
    ps_exe = shutil.which("powershell") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    ps = f"""
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut('{link_path.replace("'", "''")}')
$sc.TargetPath = '{target.replace("'", "''")}'
$sc.IconLocation = 'shell32.dll,3'
$sc.Save()
"""
    try:
        r = subprocess.run(
            [ps_exe, "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if r.returncode != 0:
            log.error(
                f"快捷方式创建失败 | link={link_path} | code={r.returncode} | "
                f"stderr={r.stderr.strip()!r}"
            )
            return
        log.info(f"快捷方式已创建 | link={link_path} | target={target}")
    except Exception:
        log.exception(f"快捷方式创建异常 | link={link_path} | target={target}")


# ── watchdog handler ─────────────────────────────────────

class DesktopHandler(FileSystemEventHandler):
    def __init__(self, config: dict):
        self.config = config
        self.target = Path(config["target"])
        self._archive_secs = _archive_seconds(config)
        self._writing: dict[str, float] = {}    # path → 写入完成时刻
        self._archiving: dict[str, float] = {}  # path → 归档期结束、开始处理时刻
        # watchdog 回调在独立线程触发；与主线程 flush_pending 共享状态需加锁
        self._lock = threading.Lock()

    def on_created(self, event):
        if not event.is_directory:
            log.info(f"文件事件 | type=created | path={event.src_path}")
            self._schedule(Path(event.src_path))

    def on_moved(self, event):
        if not event.is_directory:
            log.info(f"文件事件 | type=moved | src={event.src_path} | dest={event.dest_path}")
            self._schedule(Path(event.dest_path))

    def on_modified(self, event):
        if not event.is_directory:
            p = str(event.src_path)
            wait = self.config["wait_seconds"]
            new_ready = time.time() + wait
            with self._lock:
                if p in self._writing:
                    self._writing[p] = new_ready
                    bump = True
                else:
                    bump = False
            if bump:
                log.info(f"写入中 | path={p} | 防抖重置 wait={wait}s")

    def _schedule(self, path: Path):
        if reason := should_ignore_file(path, self.config):
            log.info(f"已忽略 | file={path.name} | path={path} | reason={reason}")
            return
        p = str(path)
        wait = self.config["wait_seconds"]
        write_ready = time.time() + wait
        with self._lock:
            self._archiving.pop(p, None)
            self._writing[p] = write_ready
        log.info(
            f"已入队 | file={path.name} | path={path} | size={_file_size(path)} | "
            f"写入等待={wait}s | 写入完成={_fmt_time(write_ready)}"
        )

    def _ignore_reason(self, path: Path) -> str | None:
        return should_ignore_file(path, self.config)

    def _should_ignore(self, path: Path) -> bool:
        return should_ignore_file(path, self.config) is not None

    def _enter_archive(self, p_str: str, path: Path):
        if self._archive_secs <= 0:
            log.info(f"写入完成 | file={path.name} | 无归档期，立即处理")
            self._process_file(p_str, path)
            return
        process_at = time.time() + self._archive_secs
        with self._lock:
            self._archiving[p_str] = process_at
        log.info(
            f"进入归档期 | file={path.name} | 保留桌面 | "
            f"时长={_archive_period_label(self.config)} | 归档截止={_fmt_time(process_at)}"
        )

    def _process_file(self, p_str: str, path: Path):
        # process_file 涉及网络/磁盘 IO，不持锁执行
        process_file(path, self.config, trigger="auto")
        with self._lock:
            self._writing.pop(p_str, None)
            self._archiving.pop(p_str, None)

    def flush_pending(self):
        now = time.time()

        # 在锁内取快照并删除，IO 操作在锁外执行
        with self._lock:
            write_ready = [p for p, t in self._writing.items() if now >= t]
            for p_str in write_ready:
                del self._writing[p_str]

        for p_str in write_ready:
            path = Path(p_str)
            if not path.exists() or not path.is_file():
                log.warning(f"写入完成跳过 | path={p_str} | reason=文件不存在或非普通文件")
                continue
            self._enter_archive(p_str, path)

        with self._lock:
            archive_ready = [p for p, t in self._archiving.items() if now >= t]
            for p_str in archive_ready:
                del self._archiving[p_str]

        for p_str in archive_ready:
            self._process_file(p_str, Path(p_str))


# ── 主入口 ───────────────────────────────────────────────

def load_config() -> dict:
    if not CONFIG_PATH.exists():
        if EXAMPLE_CONFIG_PATH.exists():
            shutil.copy(EXAMPLE_CONFIG_PATH, CONFIG_PATH)
            log.warning(
                f"已从 config.example.json 创建 {CONFIG_PATH.name}，"
                "请填写 api_key、desktop、target 后重启"
            )
        else:
            return DEFAULT_CONFIG.copy()

    with open(CONFIG_PATH, encoding="utf-8") as f:
        user_cfg = json.load(f)
    user_cfg = {k: v for k, v in user_cfg.items() if not str(k).startswith("__")}
    cfg = {**DEFAULT_CONFIG, **user_cfg}
    if not cfg.get("target"):
        log.error(
            f"配置缺少 target | 请编辑 {CONFIG_PATH} 设置归档根目录（绝对路径）"
        )
    return cfg


def run_daemon():
    _enable_rotating_log()
    config = load_config()

    model = config.get("model", "")
    needs_key = not any(model.startswith(p) for p in ("ollama/", "ollama_chat/"))
    if needs_key and not config.get("api_key"):
        print("请先在 config.json 中填入 api_key")
        sys.exit(1)
    err = _validate_target(config)
    if err:
        print(err)
        log.error(err)
        sys.exit(1)

    litellm.suppress_debug_info = True
    target = Path(config["target"])
    target.mkdir(parents=True, exist_ok=True)

    log.info("=" * 60)
    log.info(f"桌面整理器启动 | v{__version__} | pid={os.getpid()} | log={LOG_PATH}")
    log.info(f"归档历史 | {ARCHIVE_HISTORY_PATH}")
    log.info(f"监控目录 | {config['desktop']}")
    system_desktop = _get_windows_desktop_directory()
    if system_desktop:
        log.info(f"系统桌面 | {system_desktop}")
        try:
            if _path_key(system_desktop) != _path_key(Path(config["desktop"])):
                log.warning(
                    "建议将 config.json 中 desktop 改为系统桌面路径，"
                    "或确认批量整理日志中的扫描根目录已覆盖全部文件"
                )
        except OSError:
            pass
    legacy = Path.home() / "Desktop"
    if legacy.is_dir() and _dir_has_entries(legacy):
        try:
            if _path_key(legacy) != _path_key(Path(config["desktop"])):
                log.info(
                    f"旧版 Desktop 仍有内容 | {legacy} | "
                    "自动监听仅覆盖 config desktop；批量整理会一并扫描"
                )
        except OSError:
            pass
    log.info(f"归档目录 | {config['target']}")
    log.info(f"AI 模型 | {config['model']}")
    log.info(f"API 地址 | {config.get('api_base') or '(default)'}")
    log.info(f"API Key | {_mask_key(config.get('api_key', ''))}")
    log.info(f"等待写入 | {config['wait_seconds']}s | 未知分类 | {config['unknown_folder']}")
    log.info(f"归档期 | {_archive_period_label(config)}")
    log.info(f"分类黑名单 | {config.get('category_blacklist') or '(none)'}")
    log.info(f"忽略扩展 | {config['ignore_extensions']}")
    log.info(f"忽略文件名 | {config['ignore_names']}")
    log.info("=" * 60)

    shortcut = Path(config["desktop"]) / "SyncDesktop.lnk"
    if not shortcut.exists():
        create_folder_shortcut(config["target"], str(shortcut))
    else:
        log.info(f"快捷方式已存在 | {shortcut}")

    handler = DesktopHandler(config)
    observer = Observer()
    watch_roots = resolve_desktop_scan_roots(config)
    if not watch_roots:
        # 至少把 config.desktop 作为兜底（即便不存在也保持原行为，方便日志看错误）
        watch_roots = [Path(config["desktop"])]
    for root in watch_roots:
        try:
            observer.schedule(handler, str(root), recursive=True)
            log.info(f"已监听 | {root}")
        except OSError as e:
            log.error(f"监听失败 | {root} | {e}")
    observer.start()
    log.info(f"监听已启动 | 共 {len(watch_roots)} 个根目录 | 等待桌面新文件...")

    try:
        while True:
            handler.flush_pending()
            time.sleep(1)
    except KeyboardInterrupt:
        log.info("收到停止信号 | 正在关闭...")
        observer.stop()
    observer.join()
    log.info("桌面整理器已停止")


def run_archive_now(file_path: str, *, show_ui: bool = True) -> int:
    """右键立即归档：跳过归档期，直接分类并移动。"""
    config = load_config()
    if not _validate_api_config(config):
        if show_ui:
            _notify_messagebox("DesktopOrganizer", "未配置 api_key，无法归档")
        return 1
    err = _validate_target(config)
    if err:
        log.error(f"立即归档失败 | {err}")
        if show_ui:
            _notify_messagebox("DesktopOrganizer", err)
        return 1

    litellm.suppress_debug_info = True
    path = Path(file_path).resolve()
    log.info(f"立即归档 | file={path.name} | path={path}")

    if not path.exists():
        log.error(f"立即归档失败 | 文件不存在 | {path}")
        if show_ui:
            _notify_messagebox("DesktopOrganizer", f"文件不存在：\n{path}")
        return 1
    if not path.is_file():
        log.error(f"立即归档失败 | 非普通文件 | {path}")
        if show_ui:
            _notify_messagebox("DesktopOrganizer", f"不是普通文件：\n{path}")
        return 1

    ui = ArchiveProgressUI() if show_ui else None
    if ui and ui.enabled:
        ui.set_indeterminate("正在归档...", path.name)

    ok = process_file(path, config, trigger="manual")

    if ui and ui.enabled:
        if ok:
            ui.show_done("归档完成", f"已移动：{path.name}")
        else:
            ui.show_done(
                "未移动",
                f"{path.name}\n可能原因：黑名单分类、AI 失败或已被忽略",
                auto_close_ms=10000,
            )
        ui.wait_until_closed()
    elif show_ui and ok:
        _notify_messagebox("DesktopOrganizer", f"归档完成：{path.name}")
    elif show_ui:
        _notify_messagebox("DesktopOrganizer", f"未移动：{path.name}")

    return 0 if ok else 2


def run_archive_many(file_paths: list[str], *, show_ui: bool = True) -> int:
    """SendTo 多选文件场景：依序归档所有给定文件，共用一个进度窗。"""
    config = load_config()
    if not _validate_api_config(config):
        if show_ui:
            _notify_messagebox("DesktopOrganizer", "未配置 api_key，无法归档")
        return 1
    err = _validate_target(config)
    if err:
        log.error(f"批量立即归档失败 | {err}")
        if show_ui:
            _notify_messagebox("DesktopOrganizer", err)
        return 1

    litellm.suppress_debug_info = True
    paths = [Path(p).resolve() for p in file_paths]
    log.info(f"批量立即归档 | count={len(paths)}")

    ui = ArchiveProgressUI(title="DesktopOrganizer - 立即归档") if show_ui else None
    if ui and ui.enabled:
        ui.set_progress(0, len(paths), f"开始归档 {len(paths)} 个文件", "")

    archived = 0
    for i, path in enumerate(paths, 1):
        if not path.exists() or not path.is_file():
            log.warning(f"跳过 | path={path} | reason=不存在或非普通文件")
            if ui and ui.enabled:
                ui.set_progress(i, len(paths), f"跳过 ({i}/{len(paths)})", path.name)
            continue
        if ui and ui.enabled:
            ui.set_progress(i - 1, len(paths), f"正在归档 ({i}/{len(paths)})", path.name)
        if process_file(path, config, trigger="sendto"):
            archived += 1
        if ui and ui.enabled:
            ui.set_progress(i, len(paths), f"已完成 ({i}/{len(paths)})", path.name)

    if ui and ui.enabled:
        ui.show_done(
            f"归档完成 {archived}/{len(paths)}",
            f"未移动 {len(paths) - archived} 个",
            auto_close_ms=10000,
        )
        ui.wait_until_closed()
    elif show_ui:
        _notify_messagebox("DesktopOrganizer", f"归档完成 {archived}/{len(paths)}")
    return 0 if archived > 0 else 2


def _validate_api_config(config: dict) -> bool:
    model = config.get("model", "")
    needs_key = not any(model.startswith(p) for p in ("ollama/", "ollama_chat/"))
    if needs_key and not config.get("api_key"):
        log.error("未配置 api_key，无法归档")
        return False
    return True


def _validate_target(config: dict) -> str | None:
    """返回 None 表示 target 有效；否则返回面向用户的错误说明。"""
    raw = config.get("target") or ""
    if not raw or not str(raw).strip():
        return "归档目录未配置：请在 config.json 中填入 target 绝对路径"
    p = Path(raw)
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return f"归档目录不可创建：{p}\n{e}"
    if not p.is_dir():
        return f"归档目录无效：{p}"
    return None


# ── 单实例锁（防止并发 --archive-all） ───────────────────

ARCHIVE_ALL_LOCK_PATH = TOOL_DIR / ".archive_all.lock"


class _ArchiveAllLock:
    def __init__(self, path: Path = ARCHIVE_ALL_LOCK_PATH):
        self.path = path
        self.fh = None

    def __enter__(self):
        try:
            # 'x' 模式：文件已存在则抛 FileExistsError，自带原子性
            self.fh = open(self.path, "x", encoding="utf-8")
            self.fh.write(f"pid={os.getpid()}\nstart={datetime.now().isoformat()}\n")
            self.fh.flush()
            return self
        except FileExistsError:
            # 尝试读取已存在 lock 的 pid，判断是否陈旧
            stale = self._is_stale()
            if stale:
                log.warning(f"清理陈旧锁文件 | {self.path}")
                try:
                    self.path.unlink()
                except OSError:
                    pass
                # 再试一次
                try:
                    self.fh = open(self.path, "x", encoding="utf-8")
                    self.fh.write(f"pid={os.getpid()}\nstart={datetime.now().isoformat()}\n")
                    return self
                except FileExistsError:
                    raise RuntimeError("另一个批量整理仍在运行")
            raise RuntimeError("另一个批量整理仍在运行")

    def __exit__(self, *_):
        if self.fh:
            try:
                self.fh.close()
            except Exception:
                pass
        try:
            self.path.unlink()
        except OSError:
            pass

    def _is_stale(self) -> bool:
        """如果锁文件超过 30 分钟未更新，视为遗留。"""
        try:
            mtime = self.path.stat().st_mtime
            return (time.time() - mtime) > 1800
        except OSError:
            return True


def _display_path_for_scan(path: Path, scan_roots: list[Path]) -> str:
    resolved = path.resolve()
    for root in scan_roots:
        try:
            return str(resolved.relative_to(root.resolve()))
        except ValueError:
            continue
    return path.name


def run_archive_all(*, show_ui: bool = True) -> int:
    """桌面空白处右键：整理配置目录下全部存量文件（跳过归档期）。"""
    config = load_config()
    if not _validate_api_config(config):
        if show_ui:
            _notify_messagebox("DesktopOrganizer", "未配置 api_key，无法整理")
        return 1
    err = _validate_target(config)
    if err:
        log.error(f"批量整理失败 | {err}")
        if show_ui:
            _notify_messagebox("DesktopOrganizer", err)
        return 1

    # 单实例锁：避免双击菜单导致并发 shutil.move 抢同一文件
    try:
        lock_ctx = _ArchiveAllLock().__enter__()
    except RuntimeError as e:
        log.warning(f"批量整理跳过 | {e}")
        if show_ui:
            _notify_messagebox("DesktopOrganizer", f"{e}\n请等待当前任务完成。")
        return 3
    try:
        return _run_archive_all_locked(config, show_ui=show_ui)
    finally:
        lock_ctx.__exit__(None, None, None)


def _run_archive_all_locked(config: dict, *, show_ui: bool) -> int:
    litellm.suppress_debug_info = True
    scan_roots = resolve_desktop_scan_roots(config)
    if not scan_roots:
        log.error(f"批量整理失败 | 无可用桌面目录 | config={config['desktop']}")
        if show_ui:
            _notify_messagebox("DesktopOrganizer", f"桌面目录不存在：\n{config['desktop']}")
        return 1

    candidates, scan_stats = scan_desktop_files(config, roots=scan_roots)
    log.info("=" * 60)
    log.info(
        f"批量整理开始 | 扫描根={scan_stats['roots']} | "
        f"发现文件={scan_stats['files_seen']} | 待处理={len(candidates)} | "
        f"忽略={scan_stats['ignored']} | "
        f"顶层={scan_stats['top_level']} | 子目录内={scan_stats['in_subdirs']}"
    )
    log.info("=" * 60)

    ui = ArchiveProgressUI(title="DesktopOrganizer - 批量整理") if show_ui else None

    if not candidates:
        log.info("批量整理结束 | 无待处理文件")
        if ui and ui.enabled:
            ui.show_done("无需整理", "桌面上没有待处理的文件")
            ui.wait_until_closed()
        elif show_ui:
            _notify_messagebox("DesktopOrganizer", "桌面上没有待处理的文件")
        return 0

    if ui and ui.enabled:
        ui.set_progress(
            0,
            len(candidates),
            f"开始整理，共 {len(candidates)} 个文件",
            f"含子文件夹内 {scan_stats['in_subdirs']} 个",
        )

    archived = 0
    for i, path in enumerate(candidates, 1):
        rel = _display_path_for_scan(path, scan_roots)
        log.info(f"批量进度 | {i}/{len(candidates)} | file={rel}")
        if ui and ui.enabled:
            ui.set_progress(
                i - 1,
                len(candidates),
                f"正在处理 ({i}/{len(candidates)})",
                rel,
            )
        if process_file(path, config, trigger="batch"):
            archived += 1
        if ui and ui.enabled:
            ui.set_progress(
                i,
                len(candidates),
                f"已完成 ({i}/{len(candidates)})",
                rel,
            )
        if i < len(candidates):
            # AI 调用本身已是限流主体；0.2s 仅为 UI 刷新留余地
            time.sleep(0.2)

    skipped = len(candidates) - archived
    log.info("=" * 60)
    log.info(
        f"批量整理完成 | 共={len(candidates)} | 已归档={archived} | "
        f"未移动={skipped}（忽略/黑名单/失败）"
    )
    log.info("=" * 60)

    summary = f"整理完成：已归档 {archived} / {len(candidates)}"
    detail = f"未移动 {skipped} 个（黑名单 / 失败 / 忽略）"
    if ui and ui.enabled:
        ui.show_done(summary, detail, auto_close_ms=12000)
        ui.wait_until_closed()
    elif show_ui:
        _notify_messagebox("DesktopOrganizer", f"{summary}\n{detail}")

    # 0 = 至少有一个被归档; 2 = 有候选但全部未归档（疑似 API 失败/全黑名单等）
    if archived > 0:
        return 0
    return 2


def main():
    parser = argparse.ArgumentParser(description="DesktopOrganizer")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--archive",
        metavar="FILE",
        nargs="+",
        help="立即归档指定文件（跳过归档期）；支持一次传多个文件",
    )
    parser.add_argument(
        "--archive-all",
        action="store_true",
        help="整理桌面全部存量文件（跳过归档期）",
    )
    parser.add_argument(
        "--no-ui",
        action="store_true",
        help="不显示进度窗口（仅写日志）",
    )
    args = parser.parse_args()
    show_ui = not args.no_ui

    if args.archive_all:
        sys.exit(run_archive_all(show_ui=show_ui))
    if args.archive:
        if len(args.archive) == 1:
            sys.exit(run_archive_now(args.archive[0], show_ui=show_ui))
        sys.exit(run_archive_many(args.archive, show_ui=show_ui))
    run_daemon()


def _main_with_dialog_on_error():
    """pythonw 下无 stderr；任何启动期异常必须弹窗，否则用户右键无响应。"""
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        log.exception("致命错误")
        try:
            import traceback
            tb = traceback.format_exc()
            _notify_messagebox(
                "DesktopOrganizer 出错",
                f"启动失败，请查看 organizer.log\n\n{tb.splitlines()[-1] if tb else ''}",
            )
        finally:
            sys.exit(1)


if __name__ == "__main__":
    _main_with_dialog_on_error()
