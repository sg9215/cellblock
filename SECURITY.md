# Security policy

## Guarantees

- **Read-only.** The audited file is never modified; the only writes
  are the two reports requested, written atomically (temp file +
  `os.replace`) into an existing directory.
- **Offline.** No socket/urllib/requests code exists in the engine; a
  test (`test_engine_has_no_network_imports`) pins this. URLs found
  inside workbooks are reported as data and never followed.
- **No execution.** No eval/exec/subprocess; formulas are classified
  by shape, never evaluated. VBA binaries are flagged, never run.
- **Fail-closed budgets.** Entry count, uncompressed sizes, and
  compression ratios are checked from zip metadata *before* any part
  is decompressed; violations refuse the audit rather than risk a
  partial scan masquerading as a clean one.
- **DTD refusal.** Parts carrying `<!ENTITY`/`<!DOCTYPE` are refused
  before parse - the XML expansion class is removed, not mitigated.
- **Masking.** Credential-shaped values are masked (sha256-derived
  digest) at Finding-construction time, so every surface - JSON,
  Markdown, stdout, stderr - carries the mask, never the value.
- **Inert rendering.** Untrusted text is HTML-escaped and
  pipe/backtick-neutralized in Markdown; control and
  invisible-direction Unicode is escaped to `\u` form.
- **Symlink refusal.** Both inputs and report paths that are symlinks
  are refused.
- **Determinism.** Re-auditing a file yields byte-identical reports;
  CI replays the committed showcase on every push.

## Reporting a vulnerability

Open a GitHub issue with the reproduction workbook (a synthetic one,
please - no live credentials). Describe the finding code you expect to
fire but does not, or the budget you expect to refuse but does not.

## Known limitations

- Shape-based detection covers the documented attack classes
  (OWASP CSV injection, DDE advisory patterns, hidden-sheet leaks);
  novel obfuscated equivalents can pass. This is a triage gate, not a
  sandbox verdict.
- VBA macros are flagged (CB-015), not analyzed - an honest boundary.
- Encrypted/OLE files are refused as opaque.
- `xlsx`-adjacent legacy formats (xls BIFF, xlsm wrapped in CFB) are
  refused rather than half-read.
