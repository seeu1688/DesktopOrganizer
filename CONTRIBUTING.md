# Contributing

Thanks for your interest in DesktopOrganizer! This document covers everything you need to set up a development environment, run the tests, and ship a change.

By participating you agree to the **[Code of Conduct](CODE_OF_CONDUCT.md)**.

---

## Development setup

### Requirements

- Windows 10 / 11 (the tool depends on Windows shell APIs and Scheduled Tasks)
- Python 3.11+
- An LLM API key for end-to-end testing (or a local Ollama instance)

### First-time setup

```powershell
git clone https://github.com/YOUR_USERNAME/DesktopOrganizer.git
cd DesktopOrganizer

# Use a venv so deps don't pollute the system Python
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# Local config (never committed)
copy config.example.json config.json
# Edit config.json: set target, desktop, api_key
```

### Running the daemon in the foreground (debugging)

```powershell
python organizer.py
```

`Ctrl+C` to stop. The daemon prints to stdout *and* writes to `organizer.log`.

### Iterating on the right-click flow

Re-register menus after pulling new code or changing labels:

```powershell
powershell -ExecutionPolicy Bypass -File .\register_menu.ps1
```

---

## Running the test suite

47 tests live under `tests/` using Python's stdlib `unittest` (no extra dependency required).

```powershell
# All tests
python -m unittest discover tests -v

# Single module
python -m unittest tests.test_organizer -v

# Single class
python -m unittest tests.test_organizer.TestEntitiesSimilar -v

# Single test
python -m unittest tests.test_organizer.TestEntitiesSimilar.test_should_merge -v
```

### What the suite covers

| Module | Focus |
|--------|-------|
| `test_organizer.py` | aggregation, canonicalize, blacklist, meaningful-name detection, JSON parse fallback, API retry, thread safety, exit codes, target validation, single-instance lock, SendTo multi-file, argparse shape |
| `test_merge_categories.py` | end-to-end union-find on a real tmp filesystem; subdir preservation; conflict naming; short-word safety |
| `test_e2e_fragmentation.py` | full pipeline: 12 files / 10 AI variants → final directory structure with and without aggregation |

### Adding tests

- Use `unittest` (no `pytest`) so we don't add a dependency for contributors.
- Patch `organizer.litellm.completion` instead of making real API calls.
- For filesystem tests, use `tempfile.mkdtemp(prefix="dotest_")` and clean up in `tearDown`.
- New code should come with regression tests, especially for the aggregation rules — they're the heart of the project.

---

## Code style

- **Python 3.11+** syntax (`str | None`, `list[str]`, PEP 604) is required.
- **Minimal scope** — fix the bug, don't refactor neighbouring code. Bundle unrelated cleanups in a separate PR.
- **No comments explaining what the code does** — names and structure should carry that. Only write a comment when the *why* is non-obvious (hidden invariant, surprising fix).
- **Match existing logging conventions**: `log.info(f"动作 | key1={v1} | key2={v2}")` — one line per state transition, pipe-separated key/value pairs.
- **No silent failures under `pythonw`** — every CLI entry point must route fatal errors through `_notify_messagebox`. The top-level `_main_with_dialog_on_error` is a safety net, but explicit error UX is better.
- **Threading**: any state shared between the watchdog callback thread and the main thread must go through `DesktopHandler._lock`. Never call IO (`process_file`) while holding the lock.

---

## Project layout

```
organizer.py            # Everything: daemon, CLI, classify, watcher, UI, lock, logging
merge_categories.py     # Offline tool that imports from organizer
config.example.json     # Template (the real config.json is .gitignored)
install.ps1             # pip + scheduled task + menus
register_menu.ps1       # Just the menus (rerun after moving the tool dir)
common.ps1              # Python detection / version check
start.bat               # Manual background start
menu_label*.txt         # UTF-8 labels for shell menus (one line, # comments allowed)
tests/                  # unittest suite
.github/
  workflows/tests.yml   # CI: windows-latest × Python 3.11/3.12/3.13
  ISSUE_TEMPLATE/       # Bug + feature request forms
  PULL_REQUEST_TEMPLATE.md
```

---

## Commit messages

Imperative mood, first line under 70 chars. Body explains *why* not *what* if non-obvious.

```
Fix aggregation merging AI into OpenAI

Short ASCII substrings (≤3 chars) embedded mid-word in a longer name
were being treated as topic refinements. Tighten to "startswith only"
and require 4+ chars for ASCII, 2+ for CJK.
```

Use `Fix:`, `Add:`, `Change:`, `Remove:` prefixes when it improves scanning, but not required.

---

## Pull requests

Before opening a PR:

- [ ] Tests pass locally (`python -m unittest discover tests`)
- [ ] New behaviour has a test
- [ ] `CHANGELOG.md` updated under `[Unreleased]`
- [ ] `README.md` updated if user-visible behaviour or config changed
- [ ] No `config.json`, logs, or API keys in the diff (`git diff --stat` to confirm)

GitHub Actions will run the test matrix on `windows-latest` (Python 3.11/3.12/3.13). PRs need green CI before merge.

---

## Release flow (maintainers)

1. Update `__version__` in `organizer.py`
2. Move `CHANGELOG.md`'s `[Unreleased]` content under a new `[X.Y.Z] - YYYY-MM-DD` heading
3. Update the version comparison links at the bottom of `CHANGELOG.md`
4. Bump the `Supported versions` table in `SECURITY.md`
5. Commit: `Release vX.Y.Z`
6. Tag: `git tag -a vX.Y.Z -m "vX.Y.Z"`
7. Push: `git push && git push --tags`
8. Create a GitHub Release from the tag; paste the changelog section as the release notes

---

## Reporting issues

Use the **[issue templates](https://github.com/YOUR_USERNAME/DesktopOrganizer/issues/new/choose)**. For bugs, the relevant lines of `organizer.log` (with API key redacted) are usually enough to diagnose.

For security issues, **do not open a public issue** — see [SECURITY.md](SECURITY.md).
