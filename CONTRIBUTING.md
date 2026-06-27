# Contributing

Thank you for your interest in DesktopOrganizer!

## Development setup

1. Clone the repository
2. Copy `config.example.json` to `config.json` and fill in your paths and API key
3. Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

4. Run in foreground for debugging:

```powershell
python organizer.py
```

## Pull requests

- Keep changes focused; one feature or fix per PR
- Match existing code style (minimal scope, no unrelated refactors)
- Update `README.md` and `CHANGELOG.md` when behavior or config changes
- Do **not** commit `config.json`, logs, or API keys

## Issues

When reporting bugs, please include:

- Windows version
- Python version (`python --version`)
- Relevant lines from `organizer.log`
- Steps to reproduce
