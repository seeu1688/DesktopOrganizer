<!--
Thanks for the PR! A short, focused PR with a test is much easier to merge.
For non-trivial changes, please open an issue first so we can discuss the approach.
-->

## Summary

<!-- One paragraph: what the PR does and *why*. The "why" is the part that ages well. -->

## Changes

- 

## How to verify

<!-- Reviewer should be able to follow these steps and confirm the change works. -->

```powershell
python -m unittest discover tests
```

## Checklist

- [ ] Tests pass locally (`python -m unittest discover tests`)
- [ ] New behavior has a test (or the lack of one is justified)
- [ ] `CHANGELOG.md` updated under `[Unreleased]`
- [ ] `README.md` updated if user-visible behavior or config keys changed
- [ ] No `config.json`, real API keys, or `organizer.log` snippets in the diff
- [ ] Commit messages are clear and self-contained

## Linked issues

<!-- e.g. Closes #42, refs #17 -->
