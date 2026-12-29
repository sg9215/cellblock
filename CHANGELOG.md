# Changelog

All notable changes to this project will be documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-29

Initial release.

- `audit`: offline, read-only OOXML workbook triage - 18 finding
  codes across container (zip-slip, duplicate entries), package
  (broken relationships, duplicate sheet names, out-of-range shared
  strings, off-grid refs), formula-shape (DDE command-launch,
  HYPERLINK exfil, WEBCALL functions, external workbook
  indexes, CSV-injection spawn strings) and content layers (hidden
  sheets with live data, white-on-white values, macro binaries,
  secret-bearing URLs, provenance claims).
- Fail-closed refusals: encrypted CFB containers, non-workbooks,
  DTD-bearing parts, and budget violations (entries, sizes, ratios,
  cells, shared strings) - a refused audit is never reported clean.
- Deterministic JSON + Markdown reports with cited, masked evidence;
  byte-identical on re-audit; CI replays the committed showcase.
- 91 unit and adversarial tests; example fixtures include a hostile
  workbook (17 findings), a clean control, a bomb and an encrypted
  container.
