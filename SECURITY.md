# Security Policy

## Supported versions

| Version | Supported |
| ------- | --------- |
| 1.1.x   | :white_check_mark: |
| 1.0.x   | :x:               |

Security fixes target the latest minor line. Older versions get no backports unless the issue is critical and the fix is trivial.

## Reporting a vulnerability

**Do not open a public GitHub issue for security problems.**

Email the maintainer at the address listed on the repository's GitHub profile, or use [GitHub's private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing/privately-reporting-a-security-vulnerability) on this repo.

Please include:

- Affected version (`python organizer.py --version`)
- Reproduction steps or proof-of-concept
- Impact assessment (data exfiltration / RCE / DoS / etc.)
- Your preferred attribution (or "anonymous")

We aim to acknowledge reports within **72 hours** and to ship a fix or mitigation within **14 days** for critical issues.

## Threat model

DesktopOrganizer reads files from your desktop and sends extracted content to an external LLM API. Two implications to be aware of:

### Data leaves the machine

When using a cloud model (`dashscope/*`, `openai/*`, `anthropic/*`, `moonshot/*`, etc.), the tool sends:

- File names (always)
- File content excerpts up to ~3000 characters for text formats (PDF, DOCX, XLSX, TXT, MD, CSV, JSON, LOG)
- Full image bytes (base64) for vision-capable models
- The list of existing category directory names in your archive root

That content is subject to the chosen provider's privacy and retention policies.

**If you regularly handle sensitive files (PII, contracts, source code with secrets), use a local model:**

```json
{
  "model": "ollama/qwen2.5:7b",
  "api_base": "http://localhost:11434"
}
```

With Ollama, nothing leaves the machine.

### Files move automatically

The daemon moves files from the desktop to the archive root without confirmation. If the AI mis-classifies, the file goes to the wrong directory but is **never deleted**. Recover via `archive_history.jsonl`:

```powershell
Select-String -Path .\archive_history.jsonl -Pattern "filename_part"
```

### API key handling

- `config.json` (which holds `api_key`) is git-ignored. The repo only ships `config.example.json`.
- API keys are masked in logs (`sk-a...wx12`).
- If you accidentally commit `config.json`:
  1. Rotate the key immediately on the provider's dashboard
  2. `git rm --cached config.json && git commit`
  3. Force-push and rewrite history if the commit is already public: [GitHub: removing sensitive data](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository)

### Scope this project does *not* attempt to defend against

- **Local attackers with filesystem access** — they can read `config.json` directly, or watch the desktop themselves.
- **Compromised LLM providers** — anything sent to the API is in the provider's hands.
- **Malicious files dropped on the desktop** — text extraction relies on `pdfplumber`, `python-docx`, `openpyxl`. A crafted file could trigger a parser CVE; keep dependencies up to date (`pip install -U -r requirements.txt`).
