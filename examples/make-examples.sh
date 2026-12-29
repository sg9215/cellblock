#!/usr/bin/env bash
# Build fixtures and regenerate every committed report from engine output.
# Run from the repository root:  bash examples/make-examples.sh
set -euo pipefail
cd "$(dirname "$0")/.."

python3 examples/build_fixtures.py

mkdir -p examples/reports

python3 cellblock.py audit examples/fixtures/quarterly-payouts.xlsm \
  --json examples/reports/quarterly-payouts.report.json \
  --md    examples/reports/quarterly-payouts.report.md || true

python3 cellblock.py audit examples/fixtures/revenue-clean.xlsx \
  --json examples/reports/revenue-clean.report.json \
  --md    examples/reports/revenue-clean.report.md || true

python3 cellblock.py audit examples/fixtures/bomb.xlsx \
  --json examples/reports/bomb.report.json \
  --md    examples/reports/bomb.report.md || true

python3 cellblock.py audit examples/fixtures/encrypted.xlsx \
  --json examples/reports/encrypted.report.json \
  --md    examples/reports/encrypted.report.md || true

echo "fixtures + reports regenerated"
