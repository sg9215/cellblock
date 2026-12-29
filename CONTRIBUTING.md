# Contributing

Thanks for improving cellblock.

## Development setup

```bash
git clone https://github.com/sg9215/cellblock.git
cd cellblock
cd tests && python3 -m unittest discover -v   # 91 tests, no deps
```

Python 3.10+, standard library only - please keep it that way. New
dependencies are a design smell here: the single-file zero-dependency
property is part of the security story (nothing to install, nothing to
trust, no supply chain), and cellblock deliberately avoids real
spreadsheet parsers so no code path ever resolves remote parts.

## Ground rules

- **Security first**: any change to masking, budgets, XML guards or
  formula classification must come with adversarial tests. A PR that
  weakens a check to make a test pass will be declined.
- **Determinism**: no timestamps, no randomness, no dict-order
  dependence in outputs. CI byte-replays the committed example
  artifacts - if your change alters them, regenerate with
  `bash examples/make-examples.sh` and commit both together, with an
  explanation of what changed and why.
- **Fail closed**: new inputs and edge cases should refuse loudly
  rather than guess. A refused audit (exit 2) is an honest "unknown",
  never a clean verdict.
- **Exit codes are a contract**: 0 clean, 1 findings, 2 refused, 3
  usage. If a new refusal class is needed, document it in
  references/finding-codes.md and the README first.
- **No secrets in fixtures**: synthetic credentials must contain the
  `TESTTEST` marker (the publish-time secret scan refuses anything
  else), and no real credential may ever be committed.
- **Never evaluate**: formulas are classified by shape. If someone
  proposes actually parsing formula semantics, the answer is no -
  that is a different tool with a different risk surface.

## Conventional workflow

1. Fork, branch (`feat/...`, `fix/...`), change.
2. `cd tests && python3 -m unittest discover` - all green, plus
   `bash examples/replay.sh` for byte-identical replay.
3. Commit with meaningful messages; open a pull request describing
   what changed and which finding codes or budgets are affected.
4. CI must pass on all four Python versions of the matrix.
