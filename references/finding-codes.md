# cellblock - finding codes

Every finding carries: code, severity, title, location
(`file!sheet!cell` or `file!part`), evidence (masked, truncated at 160
characters), and a note stating the risk. Severity is triage order, not
a claim about intent.

| code | severity | title | fires on |
|---|---|---|---|
| CB-001 | HIGH | entry name escapes the package | zip entry names with `..` segments, absolute paths, or drive letters; MEDIUM variant for duplicate entry names |
| CB-002 | HIGH / REFUSE | unparseable or hostile core part | CFB (encrypted OLE) containers, non-zips, missing `[Content_Types].xml` or `xl/workbook.xml`, DTD/entity declarations, non-well-formed XML. Core-part refusals exit 2; DTD in a *sheet* part is a fail-closed HIGH finding while other sheets still report |
| CB-003 | HIGH | broken relationship | sheet `r:id` missing from workbook rels, or referenced part absent from the package |
| CB-004 | MEDIUM | duplicate sheet name | two `<sheet>` elements with the same `name` |
| CB-005 | MEDIUM | shared-string index out of range | `t="s"` cell whose SST index exceeds the table |
| CB-006 | MEDIUM | cell reference outside sheet geometry | refs beyond the 16384 x 1048576 grid, or malformed |
| CB-007 | MEDIUM | oversized single formula | `<f>` longer than 8192 characters |
| CB-008 | CRITICAL | DDE / command-launching formula | `cmd\|' ...'!`, `MSEXCEL\|` pipes, `EXEC(`/`REGISTER(`/`CALL(` shapes |
| CB-009 | MEDIUM | web-call function | `WEBSERVICE`, `FILTERXML`, `RTD`, IMPORT-family in a formula |
| CB-010 | MEDIUM/HIGH | HYPERLINK formula | HIGH when the URL concatenates other cells (exfil shape), MEDIUM for a plain external URL |
| CB-011 | MEDIUM/HIGH | external workbook link | HIGH for an `xl/externalLinks` rel pointing to http(s), MEDIUM for file paths and `[1]Sheet!` index refs |
| CB-012 | MEDIUM | text value shaped like a formula | cell *text* starting with `=`, `+`, `-`, `@` (CSV-injection spawn: becomes executable on re-export) |
| CB-013 | HIGH | hidden sheet carries live data | non-empty `hidden`/`veryHidden` sheet |
| CB-014 | HIGH | invisible value | explicit font color equal to fill color on a cell with content |
| CB-015 | HIGH | binary VBA project present | `xl/vbaProject.bin` in the package |
| CB-016 | LOW | clickable external hyperlink | sheet hyperlink relationship with external target |
| CB-017 | HIGH | secret-bearing URL | any external URL whose query carries `token=`/`key=`/`password=`-shaped parameters; evidence is masked |
| CB-018 | INFO | provenance trace | `docProps/core.xml` creator / lastModifiedBy / modified, cited as evidence |

## Budget refusals (exit 2, not findings)

| budget | limit |
|---|---|
| zip entries | 4096 |
| total uncompressed | 256 MiB |
| single part uncompressed | 256 MiB |
| compression ratio per entry | 200:1 |
| cells scanned | 2,000,000 |
| shared strings | 1,000,000 |
| formula length | reported as CB-007 beyond 8192 chars |
| rendered findings | 200 (`--max-findings`, overflow flag set) |

A refusal means the audit **did not complete**; the report says so and
the verdict is `REFUSED - FAIL-CLOSED`. It must never be reported as
CLEAN.
