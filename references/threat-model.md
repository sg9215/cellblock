# Threat model

## What cellblock defends against

| threat | mechanism | code |
|---|---|---|
| Formula injection that executes OS commands when the book is opened | DDE shape detection in `<f>` | CB-008 |
| Data exfil through clickable formulas | HYPERLINK concatenation and WEBCALL functions | CB-009/CB-010 |
| Remote values injected at open time | external workbook link parts and `[n]` index refs | CB-011 |
| Text that becomes a formula on CSV re-export | spawn-prefix values | CB-012 |
| Sensitive data leaking through "deleted" tabs | hidden/veryHidden sheets with live content | CB-013 |
| Embezzlement-style concealment | font color == fill color on populated cells | CB-014 |
| Unevaluated executable code | macro binaries flagged, never trusted | CB-015 |
| Secrets embedded in external URLs | parameter-shape detection + masking | CB-017 |
| Parser abuse / resource exhaustion | budget sweep before parse, cell/string budgets | REFUSE |
| Zip-slip against downstream tooling | entry-name hazards | CB-001 |
| XML entity expansion | DTD refusal before parse | CB-002 |
| Prompt injection from workbook content | every value is inert data: masked, escaped, never followed | - |
| Credential disclosure in reports | mask-on-render in every surface | - |

Background on the attack classes: formula/CSV injection is documented
by OWASP ("CSV Injection", community.owasp.org/attacks/CSV_Injection)
and studied academically (USENIX WOOT '25, "Comma Separated
Vulnerabilities"); DDE-based execution from workbook formulas was
addressed by Microsoft Security Advisory 4053440 (2017) after the
2016-2017 campaign wave; hidden-sheet leaks are a recurring
disclosure pattern in incident reporting (hidden tabs survive casual
"delete the tab" cleanup and travel with the file).

## What cellblock does NOT defend against

- **Executed formulas.** cellblock never evaluates anything; it cannot
  tell you what a workbook *did*, only what it is shaped to do if
  trusted. The static audit is a gate, not a sandbox.
- **VBA payloads.** A macro binary is flagged (CB-015), never
  analyzed. Macro-laden workbooks need a sandbox or an emulator
  verdict; cellblock's honest answer is "unauditable binary present."
- **Semantic deceit.** A number that is simply wrong, a chart that
  lies, a label that misleads - outside scope; this is a security
  and integrity triage tool.
- **Newer/obfuscated formula tricks.** The classifier matches known
  shapes (documented in `finding-codes.md`); an unusual but equivalent
  function combination can slip through. Shapes get added as they are
  documented.
- **Excel's own parser quirks.** Real Excel is lenient in ways the
  spec is not; a file Excel repairs silently may still trip structural
  codes here. That is triage signal, not proof of maliciousness.
- **Encrypted or OLE-era formats.** Refused as opaque, by design.

## Trust boundaries

- Input: one or more workbook files, read-only, never symlinked.
- Output: JSON/Markdown reports written atomically inside an existing
  directory, never through a symlink.
- Network: none, ever. The engine has no socket/urllib/requests code;
  a test pins this.
- Side effects: none on the audited file. The only writes are the two
  reports you asked for.
