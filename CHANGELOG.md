# Changelog

## Unreleased

- Added bounded, opt-in orphan reference detection via `--skill-ref` CSV (`kind,skill` with `hook|config` only). Reports hook/config Skill names missing from the scanned inventory; omits the section when no ref file is supplied.
- Added opt-in baseline diff via `--baseline` (read a local JSON snapshot) and `--write-baseline` (explicit write only). Reports added/removed Skills and observed-call deltas; omits the section when no baseline is supplied.
- Added opt-in local HTML dashboard via `--html-report PATH`, with optional `--html-history` JSON snapshots for a simple multi-run trend panel. Default audits remain read-only and still print Markdown/JSON to stdout.

## v0.0.2 — 2026-12-01

- Added explicit `--allow-partial-claude-log` support for malformed UTF-8 Claude TSV rows: keep valid observations and disclose encoding damage and partial coverage.
- Preserved strict decoding by default; missing files, read errors and CSV encoding errors remain fail-closed.
- Expanded synthetic CLI regression tests from six to ten. No log repair, automatic collection, network upload or installer changes.

## v0.0.1 — 2026-11-12

First formal tagged release of the existing `claude-skill-audit` repository.

- Retained the original AI-guided Skill inventory, usage heat, rule–execution gap, trigger conflict and outdated-pattern review.
- Added a Python 3.9+ standard-library-only, offline **read-only** CLI for observed usage and cross-executor source visibility. Explicitly reported missing event sources as `unknown` instead of claiming zero real use.
- Added six end-to-end tests, synthetic event/Skill fixtures, a copyable no-install AI audit prompt, and a real-task Skill ON/OFF effectiveness comparison template.
- Replaced historical personal-use counts in public examples with clearly labeled synthetic data; consolidated Chinese docs and clarified limitations and privacy boundaries.
- Changed guided Skill report persistence from an automatic write to read-only output by default; ask for an explicit report destination before saving a baseline.
- Added a first-success agent guide and release notes; ensured the synthetic Hook log fixture is included despite the general `*.log` ignore rule.

No automatic Skill/config changes, event collection, network transmission, deletion, or publishing to social platforms.
