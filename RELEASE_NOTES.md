# v0.0.2 — Audit partially malformed Claude logs

## Highlights

- Add an explicit `--allow-partial-claude-log` option to the offline CLI. It skips physical Claude TSV rows that cannot be decoded as UTF-8, retains valid observations, and reports the encoding-damaged row count.
- Keep strict decoding as the default. Missing files, read errors, and malformed CSV encoding still fail rather than silently reporting complete results.
- Report `log_partial` for encoding-damaged Claude logs in opt-in mode; distinguish incomplete observation from real zero usage. Ordinary malformed-format rows remain reported via `invalid_rows`.

## First success

Follow [install.md](install.md) for a no-install synthetic demo. For an explicitly supplied Claude TSV file that fails strict decoding, rerun the same audit with `--allow-partial-claude-log`. A successful partial report is not proof of complete coverage.

## Compatibility and privacy

No change to the default strict mode, existing installer, or guided Skill behavior. The CLI remains read-only, offline, and standard-library-only; it does not repair or upload logs. Synthetic examples avoid author data. Review real reports before sharing them.

## Validation

On Python 3.11.4, candidate `4168b080c27487c49eca6af08da383124698398a` passed ten isolated CLI tests and the synthetic first-success demo. An independent static review of that candidate's diff and CLI source found no new blockers. Python 3.9 runtime and actual mid-read I/O failures were not independently tested. Final release verification is required against the tagged archive.

See [CHANGELOG.md](CHANGELOG.md) and [cli/README.md](cli/README.md).
