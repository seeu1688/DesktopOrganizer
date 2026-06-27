# DesktopOrganizer

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Platform Windows](https://img.shields.io/badge/platform-Windows%2010%2F11-lightgrey.svg)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![CI](https://github.com/YOUR_USERNAME/DesktopOrganizer/actions/workflows/tests.yml/badge.svg)](https://github.com/YOUR_USERNAME/DesktopOrganizer/actions/workflows/tests.yml)

> **English:** AI-powered Windows desktop inbox — watch new files, classify with LiteLLM, rename, and archive to your sync folder.
>
> **中文：** 监听桌面新文件 → AI 智能识别业务归属 → 自动重命名 → 归档到 SyncDesktop 或任意目标目录。

---

## Why

Your desktop becomes a dumping ground: invoices, drafts, screenshots, downloads, contracts. Sorting them manually is tedious and you stop doing it. DesktopOrganizer treats the desktop as an inbox: every new file gets read (or seen, if it's an image), classified into a business category, given a meaningful filename, and moved to a stable archive directory you can sync with OneDrive / Baidu / Dropbox.

## Features

- **Live watching** — `watchdog` picks up created/moved files; write-debounce avoids racing partial downloads
- **Configurable archive period** — keep files on the desktop for N hours/days before they vanish (or `0` for immediate)
- **AI classification via LiteLLM** — Qwen, GPT, Claude, DeepSeek, Moonshot, Ollama, anything LiteLLM speaks
- **18 business categories** — clients, projects, contracts, invoices, expenses, HR, research, reports, screenshots, …
- **Smart directory aggregation** — `项目-智文引擎`, `项目-智文引擎(DocMind)`, `项目-智文引擎方案`, `项目-智文引擎 v2` all collapse into one folder; short-word false positives like `AI` ⊂ `OpenAI` are rejected
- **Right-click archive now** — single file, multi-file SendTo, or "整理桌面全部文件" on the desktop background
- **Category blacklist** — keep selected types on the desktop forever (e.g. `截图`)
- **Searchable archive history** (`archive_history.jsonl`) — every move recorded with original name, new name, category, trigger, reason
- **Runs at logon** — Windows Scheduled Task launches `pythonw.exe` silently in the background
- **Multi-instance safe** — single-instance lock on batch mode; thread-safe daemon; multi-process log file
- **Local-only option** — point `model` at `ollama/*` and no data leaves the machine

## Quick start

### 1. Requirements

- Windows 10 / 11
- Python 3.11 or later on `PATH`
- An LLM API key (default: [DashScope / Qwen](https://dashscope.aliyun.com/)). For fully local operation use [Ollama](https://ollama.com/).

### 2. Clone & configure

```powershell
git clone https://github.com/YOUR_USERNAME/DesktopOrganizer.git
cd DesktopOrganizer

copy config.example.json config.json
# Then edit config.json: set desktop, target, api_key
```

| Key | Description | Example |
|-----|-------------|---------|
| `desktop` | Desktop path to watch (system desktop & legacy `~/Desktop` are auto-included) | `C:\Users\you\OneDrive\Desktop` |
| `target` | **Required.** Archive root directory | `D:\BaiduSyncdisk\SyncDesktop` |
| `model` | LiteLLM model id; prefix matters (`dashscope/`, `openai/`, `ollama/`, …) | `dashscope/qwen3.6-flash` |
| `api_key` | LLM API key (omit for Ollama) | `sk-...` |
| `api_base` | Override base URL (DashScope compatible mode, self-hosted, Ollama, …) | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| `archive_period` / `archive_period_unit` | How long a file stays on the desktop before archiving; `0` = immediate | `1`, `day` |
| `wait_seconds` | Debounce delay after the last write before processing | `5` |
| `unknown_folder` | Fallback category when AI can't decide | `_待分类` |
| `category_blacklist` | Categories to leave on the desktop (matches exact name or `prefix-`) | `["截图", "程序"]` |
| `category_aggregate` | Enable smart directory merging (recommended) | `true` |
| `ignore_extensions` / `ignore_names` | File types/names always skipped | `[".lnk", ".tmp"]` |

### 3. Install (one-shot)

Run from a regular (non-venv) PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

What this does:

1. `pip install -r requirements.txt`
2. Registers a logon Scheduled Task (`DesktopOrganizer`) that starts `pythonw.exe organizer.py` at sign-in
3. Calls `register_menu.ps1` to wire up right-click menus and SendTo

### 4. Verify

```powershell
Get-Content .\organizer.log -Tail 15 -Encoding UTF8
```

Drop a test `.txt` on the desktop; check `archive_history.jsonl` after `archive_period` elapses.

## Usage

### Live mode (automatic)

After `install.ps1`, files dropped on the desktop will:

1. Trigger a `created` event
2. Wait `wait_seconds` for the file to finish being written
3. Sit on the desktop for `archive_period` (`0` = immediate)
4. Get classified, renamed, and moved into `target/<category>/<date>_<summary>(<original>).<ext>`

### Right-click menus

| Trigger | What it does |
|---------|--------------|
| Right-click a file → **立即归档到 SyncDesktop** | Skip the archive period; archive this file right now |
| Right-click → **Send to** → **DesktopOrganizer** | Same as above, supports multi-select (one progress window for N files) |
| Right-click the desktop (empty space) → **整理桌面全部文件** | Batch archive every existing file across all desktop roots |

Re-register menus after moving the tool directory:

```powershell
powershell -ExecutionPolicy Bypass -File .\register_menu.ps1
```

### Command line

```powershell
python organizer.py                          # daemon (foreground for debugging)
python organizer.py --archive C:\path\f.pdf  # archive one file
python organizer.py --archive F1 F2 F3       # archive multiple files (used by SendTo)
python organizer.py --archive-all            # batch all desktop roots
python organizer.py --archive-all --no-ui    # batch silently (no progress window)
python organizer.py --version
```

Exit codes (batch / immediate modes):

| Code | Meaning |
|------|---------|
| 0 | Success (or nothing to do) |
| 1 | Config error (missing `api_key`, missing `target`, etc.) |
| 2 | Candidates existed but none archived (API failure / all blacklisted) |
| 3 | Another batch is already running (lock conflict) |

## Classification rules

Priority is top-down: the first matching rule wins.

| # | Type | Folder | Notes |
|---|------|--------|-------|
| 1 | Client | `客户-XX` | Highest priority when a buyer is identifiable |
| 2 | Project | `项目-XX` | Internal project deliverables |
| 3 | Proposal / bid | `方案-XX` | Customer-facing, pre-sales |
| 4 | Requirements / PRD | `需求-XX` | Routed into `项目-XX` if same project exists |
| 5 | Expense | `报销-XX类型` | Travel, meals, supplies |
| 6 | Contract | `合同` | |
| 7 | Invoice | `发票-销售方` | Vendor required |
| 8 | Recruiting | `招聘` | Separate from HR |
| 9 | HR | `人事-XX` | Performance, attendance, training |
| 10 | Policy / SOP | `制度` | Internal templates |
| 11 | Software / scripts | `程序-XX` | `.exe`, `.bat`, `.py`, source archives |
| 12 | Research | `研究-XX` | Whitepapers, market analyses |
| 13 | Prompts | `提示词-XX` | AI prompt templates |
| 14 | Design | `设计-XX` | Mockups, Figma exports, architecture diagrams |
| 15 | Reports | `汇报-XX` | Internal status / monthly / OKR |
| 16 | Meetings | `会议-XX` | Notes, agendas, transcripts |
| 17 | Screenshots | `截图-XX` | When AI can't infer a topic |
| 18 | Unknown | `_待分类` | Manual triage |

Rename format: `YYYY-MM-DD_summary(original_name).ext`. The `(original_name)` suffix is only appended when the original name carries information (not for `IMG_001`, `Screenshot_2025_01_15`, etc.).

## Aggregation

The aggregation layer prevents directory fragmentation. When the AI returns a category, it is:

1. **Canonicalized** — bracket annotations, version markers (`v2.0`, `final`, `草稿`), trailing noise (`方案`, `启动配置`), and year/quarter prefixes in `汇报-*` are stripped.
2. **Matched against existing dirs** — same prefix family + similar entity name → reuse the existing dir.
3. **Picked best** — the directory whose name already matches its own canonical form wins, then file count, then shorter name.

What merges:

- `项目-智文引擎` + `项目-智文引擎(DocMind)` + `项目-智文引擎方案` → all become `项目-智文引擎`
- `项目-DocMind` + `项目-DocMind v2.0` + `项目-DocMind 草稿` → all become `项目-DocMind`
- `汇报-OpenAI月度费用` + `汇报-OpenAI使用分析` + `汇报-OpenAI费用2026Q1` → all become `汇报-OpenAI`

What stays separate (regression-guarded):

- `项目-AI` ✗ `项目-OpenAI` (no — substring not at start)
- `客户-字节` ✗ `客户-阿里` (no — different entities)
- `汇报-销售` ⇆ `汇报-销售月报` ✓ (yes — refinement at start)

To clean up existing fragmented folders without re-classifying:

```powershell
python merge_categories.py --dry-run   # preview
python merge_categories.py             # apply
```

## AI model examples (LiteLLM)

| Provider | `model` | `api_base` |
|----------|---------|------------|
| Qwen (DashScope) | `dashscope/qwen3.6-flash` | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| OpenAI | `openai/gpt-4o-mini` | (default) |
| Claude (Anthropic) | `anthropic/claude-haiku-4-5-20251001` | (default) |
| DeepSeek | `deepseek/deepseek-chat` | (default) |
| Moonshot | `moonshot/moonshot-v1-8k` | `https://api.moonshot.cn/v1` |
| Ollama (local) | `ollama/qwen2.5:7b` | `http://localhost:11434` |

The prefix is mandatory — `qwen3.6-flash` (no `dashscope/`) will fail.

## Archive history

```powershell
Get-Content .\archive_history.jsonl -Tail 10 -Encoding UTF8
Select-String -Path .\archive_history.jsonl -Pattern "invoice"
```

Each record contains `time`, `status`, `trigger`, `original_name`, `original_path`, `category`, `new_name`, `dest_path`, `reason`.

## Operations

```powershell
# Start manually
.\start.bat

# Stop all instances (daemon + lingering CLI runs)
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -like '*organizer.py*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# Check the scheduled task
Get-ScheduledTask -TaskName "DesktopOrganizer"

# Re-register menus (e.g. after moving the install dir)
powershell -ExecutionPolicy Bypass -File .\register_menu.ps1

# Tail logs
Get-Content .\organizer.log -Wait -Tail 50 -Encoding UTF8
```

## Troubleshooting

| Symptom | Cause / Fix |
|---------|-------------|
| Files on desktop are never processed | Check `desktop` path; verify the scheduled task is running (`Get-ScheduledTask -TaskName DesktopOrganizer`); tail `organizer.log` |
| Everything goes to `_待分类` | Wrong model prefix or missing `dashscope/` etc.; verify `api_base` for compatible-mode endpoints |
| Right-click menu missing (Win11) | Use **Send to** menu, or run `register_menu.ps1` again, or sign out/in |
| `pip install` fails | Run outside any venv; `python -m pip install -r requirements.txt` |
| Right-click does nothing, no error | Re-install with the new version (≥ 1.1.0); silent failures are now caught and shown via MessageBox |
| Two batch jobs ran simultaneously | Fixed in 1.1.0 with single-instance lock; if it persists, delete stale `.archive_all.lock` |
| Daemon doesn't see OneDrive desktop | Fixed in 1.1.0 — daemon now watches all resolved roots; verify `organizer.log` shows `已监听 | <each path>` |

## Project layout

```
DesktopOrganizer/
├── organizer.py            # Daemon + CLI + classification + watcher
├── merge_categories.py     # Offline tool to merge fragmented dirs
├── config.example.json     # Config template (copy to config.json)
├── requirements.txt
├── install.ps1             # One-shot installer (pip + task + menus)
├── register_menu.ps1       # Re-register right-click menus
├── common.ps1              # Shared Python detection (verifies ≥ 3.11)
├── start.bat               # Manual background start
├── menu_label.txt          # Single-file menu label (UTF-8)
├── menu_label_all.txt      # Desktop-background menu label (UTF-8)
├── tests/                  # unittest suite (47 tests)
│   ├── test_organizer.py
│   ├── test_merge_categories.py
│   └── test_e2e_fragmentation.py
├── .github/
│   ├── workflows/tests.yml
│   ├── ISSUE_TEMPLATE/
│   └── PULL_REQUEST_TEMPLATE.md
├── LICENSE                 # MIT
├── README.md
├── CHANGELOG.md
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
└── SECURITY.md
```

Generated locally (git-ignored): `config.json`, `organizer.log`, `organizer.log.1-3`, `archive_history.jsonl`, `.archive_all.lock`.

## Contributing

Bug reports, feature requests, and PRs are welcome. See **[CONTRIBUTING.md](CONTRIBUTING.md)** for development setup, test instructions, and the release flow.

This project follows the **[Contributor Covenant Code of Conduct](CODE_OF_CONDUCT.md)**.

## Security

Found a vulnerability or a way to leak the API key? Please follow **[SECURITY.md](SECURITY.md)** — don't open a public issue first.

## License

[MIT](LICENSE)
