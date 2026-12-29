# cellblock examples

Every artifact here is deterministic engine output. CI regenerates the
fixtures and reports on every push and requires byte-identical results
(`examples/replay.sh`).

## Fixtures

| file | what it demonstrates | verdict |
|---|---|---|
| `fixtures/quarterly-payouts.xlsm` | the hostile showcase: DDE command-launch formula, HYPERLINK built from other cells (exfil shape), WEBSERVICE call, external workbook link over http, `[1]` external-index ref, hidden `Payout` sheet with salaries, veryHidden `Tokens` sheet, white-on-white `999`, four CSV-injection spawn strings, zip-slip entry name, macro binary, secret-bearing hyperlink rel, provenance claims | QUARANTINE (CRITICAL), 17 findings |
| `fixtures/revenue-clean.xlsx` | the false-positive control: a realistic two-sheet revenue rollup with shared strings, sums, plain numbers and inline text | CLEAN (0 findings) |
| `fixtures/bomb.xlsx` | a 3 MB zero-pad entry (compression ratio far over budget) | REFUSED - fail-closed |
| `fixtures/encrypted.xlsx` | a CFB (OLE) container header, i.e. an encrypted workbook | REFUSED - fail-closed |

The fixtures are minimal hand-built OOXML packages written by
`build_fixtures.py` (stdlib only, fixed timestamps) - they exist to be
audited, not to be opened in Excel.

The credential-shaped string inside the veryHidden sheet is synthetic
(TESTTEST-marked, runtime-concatenated by the builder); it exists to
prove that masking works and that hidden-token stashes get flagged.
No real credential is ever committed.

## Reports

`reports/*.report.json` and `reports/*.report.md` are committed engine
output for the four fixtures - including the two refusals, so the
fail-closed path is visible in version control, not just in tests.

## Scripts

- `bash examples/make-examples.sh` - rebuild fixtures + regenerate
  every report (run from the repository root)
- `bash examples/replay.sh` - the CI gate: byte-identical replay plus
  verdict pins (CLEAN control, CRITICAL showcase, both refusals)
