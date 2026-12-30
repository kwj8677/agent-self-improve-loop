# Changelog

## v1.0.0 (2026-12-30)

First stable public release. Replaces the earlier prototype CLI with the full six-gate harness.

### Added

- Select EGM, Blackbox, Contract, Promptfoo, GEPA and Retired by event. Save route IDs and record tool outcomes with `result`.
- Stage global instruction candidates with a SHA-256 digest and per-check evidence.
- Include an offline mutator, instruction and video presets, routing guidance and a four-layer topology template.

### Changed

- Run named suite checks in fresh copies and require a matching score and passing recheck before project installation.
- Count repeats from seven days of incident history. Select GEPA at two repeats or 90 instruction lines.

### Fixed

- Reject symlinked parent path components of copied profile trees, and validate the route ledger directory before recording a failure incident.
- Treat observations more than 60 seconds in the future as stale.
- Track absolute file inputs passed as `--option=/absolute/path` suite arguments as dependencies so changing them invalidates approval.
- Preserve an unobserved `observed_at` value across repeated collector failures; only legacy records fall back to `checked_at`.
- Exit non-zero when a `--apply` failure record cannot be written.

- Apply the HOME/CODEX_HOME containment guard to global mode as well (staging and approval).
- Reject profile symlinks that resolve outside the copied profile entries so approval cannot be bypassed by changing a link target.
- Reject project roots that contain CODEX_HOME or HOME anywhere below them, not only equal directories.
- Guard confusion: reject project runs and promotions whose root resolves to CODEX_HOME or the home directory (including case aliases and single-judge runs).
- Reject missing or invalid repeat counts in the latest prompt_edit record.
- Bind global approval records to the candidate SHA-256 (`route --event prompt_edit --candidate <sha256>`); unbound or other-candidate records are refused.
- Validate `--result` before writing a failure incident so a rejected route command leaves incident history unchanged.
- Recompute the `prompt_edit` required checks at approval time (Promptfoo, plus GEPA at two repeats or candidates of 90+ lines) so a trimmed ledger record cannot bypass them.
- Refuse global approval when the latest prompt_edit route record predates the staged candidate.
- Reject skipped outcomes for required checks and require a passed outcome for every required tool in the latest `prompt_edit` route. Refuse records with missing or empty required lists.
- Bind the global approval gate to the latest prompt_edit route so unrelated route calls cannot clear pending checks, and require GEPA passed for candidates of 90+ lines.
- Preserve the last observation when a collector reuses cached values. Honor explicit staleness before calculating age.
- Align routing guidance on the 90-line threshold.

### Security

- Require explicit digest approval and a passing latest `prompt_edit` route for global installation. Revalidate live inputs before replacement.
- Create exclusive backups and replace files atomically. Document subprocess privileges and redaction limits.

### Tests

- 100 tests passed on macOS with Python 3.9.6 and FFmpeg, including global approval, routing, source motion and topology freshness.
- The five author-written session traps reached five passes including one limited pass. See the [scorecard](README.md#blind-trap-suite) for the original comparison.
