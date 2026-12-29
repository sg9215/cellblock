# Engine design

cellblock is one stdlib-only Python file. It deliberately avoids
openpyxl/xlrd: those libraries instantiate a spreadsheet model and
follow more of the spec; cellblock only needs to *read* the package as
evidence and never hands the file to a parser that resolves remote
parts.

## Pipeline

```
file
  -> magic check (CFB encrypted? -> REFUSE)
  -> is_zipfile? (no -> REFUSE)
  -> zip budget sweep (entries, sizes, ratios -> REFUSE on violation)
  -> name hazards (traversal, duplicates -> CB-001)
  -> read all parts into memory (sizes already bounded by the sweep)
  -> dispatch:
       [Content_Types].xml present?  xl/workbook.xml present?
       workbook rels -> sheets, externalLinks, styles, sharedStrings
       vbaProject.bin present? (CB-015)
  -> per sheet: XML guard -> cells:
       ref sanity (CB-006), formula classification (CB-007/8/9/10/11),
       SST resolution (CB-005), text spawn check (CB-012),
       style contrast check (CB-014), hidden-sheet content (CB-013)
  -> external link parts (CB-011) + their rels
  -> sheet hyperlink rels (CB-016/CB-017)
  -> docProps provenance (CB-018)
  -> mask evidence -> render JSON + Markdown atomically
```

## Key decisions

- **Budget sweep before parse.** All budgets are checked from zip
  metadata (`infolist()`) before a single part is decompressed, so
  bomb-shaped packages cost one metadata pass, not an inflate. A
  violated budget refuses the audit (fail-closed) rather than produce
  a partial list that could be mistaken for a clean result.
- **DTD/entity refusal.** Workbooks never legitimately carry DTDs.
  Any part containing `<!ENTITY`/`<!DOCTYPE` constructs is refused
  before parsing, which removes the XML expansion class outright;
  there is no dependency on expat version behavior. A DTD inside a
  sheet part is recorded as a fail-closed HIGH finding while the rest
  of the book still reports.
- **ElementTree, namespace-qualified.** All lookups go through the
  OOXML namespaces; nothing is matched by tag text alone.
- **Formula classification by shape.** DDE detection matches the
  pipe-with-quoted-args-bang pattern and the known exec function
  family; it does not try to be a formula parser. False-positive
  control: a real revenue rollup (`SUM`, `1+2`, plain numbers) audits
  CLEAN - pinned in tests (`test_realistic_clean_book`) and in CI via
  the `revenue-clean.xlsx` fixture.
- **Content = any payload.** A cell counts as content if it has a
  value, formula, or inline string - numeric cells are data too
  (hidden salary sheets are mostly numbers).
- **Masking before rendering.** Evidence passes through `mask_text`
  (truncate, strip Cc/Cf control-format characters to `\u` escapes,
  mask credential shapes with a sha256-derived digest) at Finding
  construction time; the Markdown renderer additionally HTML-escapes
  and neutralizes pipes/backticks so untrusted text can never become
  markup or a link.
- **Determinism.** No wall-clock, no randomness, stable scan order,
  findings capped at a set limit with an overflow flag. Auditing the
  same file twice yields byte-identical reports; CI replays the
  committed examples on every push.
- **Atomic, symlink-aware output.** Reports are written to a temp file
  in the target directory and `os.replace`d into place; a symlinked
  output path is refused, as is a symlinked input.

## Exit codes

| code | meaning |
|---|---|
| 0 | audited, CLEAN |
| 1 | audited, findings present |
| 2 | REFUSED - fail-closed (encrypted, not a workbook, budget blown) |
| 3 | usage or write error |

Reports describe the last file passed on the command line; audit one
file per report for clarity.
