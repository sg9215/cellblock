## cellblock report - examples/fixtures/bomb.xlsx

**Verdict: REFUSED - FAIL-CLOSED**

The audit was **refused** and nothing was verified. A refused audit must not be treated as a clean one:

> part pad.bin has a 1026:1 compression ratio (budget 200:1) - bomb-shaped

### stats

| sheets | visible | hidden | cells | formulas | SST | ext-links | link-rels | zip-entries |
|---|---|---|---|---|---|---|---|---|
| 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |

### findings

None. Every scanned surface was inside budget and carried no formula-injection, exfil, hidden-data or corruption shape.
