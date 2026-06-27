# Changelog

All notable changes to this project will be documented in this file.

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.0.0] - 2026-06-27

### Added

- Desktop file watcher with write debounce and configurable archive period
- AI classification via LiteLLM (DashScope / OpenAI / Claude / DeepSeek / Ollama, etc.)
- 18-category business filing rules with smart rename (date + summary + original name)
- Category blacklist (`category_blacklist`)
- Archive history log (`archive_history.jsonl`)
- Right-click immediate archive (SendTo + classic shell menu)
- Logon scheduled task installer (`install.ps1`)
- Open-source release layout (`config.example.json`, docs, MIT license)

### Security

- `config.json` excluded from git; use `config.example.json` as template
