## cellblock report - examples/fixtures/encrypted.xlsx

**Verdict: REFUSED - FAIL-CLOSED**

The audit was **refused** and nothing was verified. A refused audit must not be treated as a clean one:

> workbook is an encrypted OLE container (CFB magic) - its content is opaque, so an honest audit is impossible

### stats

| sheets | visible | hidden | cells | formulas | SST | ext-links | link-rels | zip-entries |
|---|---|---|---|---|---|---|---|---|
| 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

### findings

None. Every scanned surface was inside budget and carried no formula-injection, exfil, hidden-data or corruption shape.
