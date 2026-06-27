# DesktopOrganizer

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Platform Windows](https://img.shields.io/badge/platform-Windows-lightgrey.svg)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**English:** AI-powered Windows desktop inbox — watch new files, classify with LiteLLM, rename, and archive to your sync folder.

**中文：** 监听桌面新文件 → AI 智能分类重命名 → 归档到 SyncDesktop（或任意目标目录）。支持归档期、黑名单、右键立即归档、开机自启。

---

## Features

- Watch desktop for new files (create / drag-in)
- Write debounce + configurable **archive period** (hours/days)
- AI classification & rename via **LiteLLM** (Qwen, GPT, Claude, DeepSeek, Ollama…)
- 18 business categories (client, project, invoice, research, etc.)
- **Category blacklist** — keep selected types on desktop
- **Archive history** — searchable JSONL log per file
- **Right-click archive now** (SendTo + classic menu)
- Runs silently at logon (Scheduled Task)

## Project structure

```
DesktopOrganizer/
├── organizer.py           # Main program
├── config.example.json    # Config template (copy to config.json)
├── requirements.txt
├── install.ps1            # Install deps + autostart + context menu
├── register_menu.ps1      # Re-register right-click menu
├── start.bat              # Manual background start
├── common.ps1             # Shared Python path detection
├── menu_label.txt         # Context menu label (UTF-8)
├── LICENSE
├── CHANGELOG.md
├── CONTRIBUTING.md
├── SECURITY.md
└── README.md
```

**Generated locally (git-ignored):** `config.json`, `organizer.log`, `archive_history.jsonl`, `archive_now.bat`

## Quick start

### 1. Requirements

- Windows 10 / 11
- Python 3.11+ on PATH
- An LLM API key (default: [DashScope / Qwen](https://dashscope.aliyun.com/))

### 2. Clone & configure

```powershell
git clone https://github.com/YOUR_USERNAME/DesktopOrganizer.git
cd DesktopOrganizer

copy config.example.json config.json
# Edit config.json: desktop, target, api_key
```

| Key | Description |
|-----|-------------|
| `desktop` | Desktop path to watch |
| `target` | Archive root directory |
| `model` | LiteLLM model id, e.g. `dashscope/qwen3.6-flash` |
| `api_key` | API key |
| `api_base` | API base URL (DashScope compatible mode) |
| `archive_period` / `archive_period_unit` | Delay before archiving (`0` = immediate) |
| `category_blacklist` | Categories that stay on desktop |
| `category_aggregate` | Merge similar folders (same project/topic); default `true` |

### 3. Install

```powershell
# Exit venv first if active: deactivate

powershell -ExecutionPolicy Bypass -File .\install.ps1
```

This will: install pip deps → register logon task → register context menu.

### 4. Verify

```powershell
Get-Content .\organizer.log -Tail 15 -Encoding UTF8
```

Drop a test `.txt` on desktop; check `archive_history.jsonl` after archive period.

## AI model examples (LiteLLM)

| Provider | `model` | `api_base` |
|----------|---------|------------|
| Qwen (DashScope) | `dashscope/qwen3.6-flash` | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| OpenAI | `gpt-4o-mini` | (default) |
| DeepSeek | `deepseek/deepseek-chat` | (default) |
| Moonshot | `moonshot/moonshot-v1-8k` | `https://api.moonshot.cn/v1` |
| Ollama (local) | `ollama/qwen2.5:7b` | `http://localhost:11434` |

Prefix matters — e.g. `qwen3.6-flash` without `dashscope/` will fail.

## Classification rules (priority)

| # | Type | Folder |
|---|------|--------|
| 1 | Client | `客户-XX` |
| 2 | Project | `项目-XX` |
| 3 | Proposal / bid | `方案-XX` |
| 4 | Requirements / PRD | `需求-XX` |
| 5 | Expense | `报销-XX类型` |
| 6 | Contract | `合同` |
| 7 | Invoice | `发票-销售方` |
| 8 | Recruiting | `招聘` |
| 9 | HR | `人事-XX` |
| 10 | Policy / SOP | `制度` |
| 11 | Software | `程序-XX` |
| 12 | Research | `研究-XX` |
| 13 | Prompts | `提示词-XX` |
| 14 | Design | `设计-XX` |
| 15 | Reports | `汇报-XX` |
| 16 | Meetings | `会议-XX` |
| 17 | Screenshots | `截图-XX` |
| 18 | Unknown | `_待分类` |

Rename format: `YYYY-MM-DD_summary(original_name).ext`

## Right-click archive now

| Method | Path |
|--------|------|
| **SendTo (Win11)** | Right-click file → **Send to** → **立即归档到 SyncDesktop** |
| **Classic menu** | Right-click file → **Show more options** → **立即归档到 SyncDesktop** |
| **Batch (desktop)** | Right-click **empty desktop** → **整理桌面全部文件** |
| **CLI (single)** | `python organizer.py --archive "C:\path\file.pdf"` |
| **CLI (batch)** | `python organizer.py --archive-all` |

Re-register menu: `.\register_menu.ps1`

> Batch mode **recursively scans** all files under configured desktop root(s): `config.json` → `desktop`, Windows system desktop (OneDrive redirect), and legacy `~/Desktop` if it still has content. Skips ignored types and `category_blacklist`. A **progress window** shows current file and summary; click **查看日志** for details. Use `--no-ui` to suppress the window.

## Archive history

```powershell
Get-Content .\archive_history.jsonl -Tail 10 -Encoding UTF8
Select-String -Path .\archive_history.jsonl -Pattern "invoice"
```

Fields: `time`, `original_name`, `dest_path`, `category`, `trigger` (auto/manual), `status`

## Common commands

```powershell
# Start manually
.\start.bat

# Stop all instances
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -like '*organizer.py*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# Scheduled task
Get-ScheduledTask -TaskName "DesktopOrganizer"
```

## Publish to GitHub

```powershell
cd DesktopOrganizer
git init
git add .
git status   # confirm config.json is NOT listed
git commit -m "Initial release v1.0.0"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/DesktopOrganizer.git
git push -u origin main
```

> **Never commit `config.json`** — it contains your API key. Only `config.example.json` goes to the repo.

## FAQ

| Issue | Fix |
|-------|-----|
| Files not processed | Check `desktop` path; only **new** top-level files |
| All go to `_待分类` | Use `dashscope/` prefix + compatible-mode `api_base` |
| Context menu missing (Win11) | Use **Send to** or run `register_menu.ps1` |
| pip install fails | Run outside venv; `python -m pip install -r requirements.txt` |

## License

[MIT](LICENSE) — see [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
