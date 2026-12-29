#!/usr/bin/env bash
# CI gate: the committed fixtures and reports must regenerate byte-for-byte
# from the engine, and the clean control must stay CLEAN.
set -euo pipefail
cd "$(dirname "$0")/.."

cp examples/fixtures/quarterly-payouts.xlsm /tmp/cb-hostile-before.xlsm
cp examples/reports/quarterly-payouts.report.json /tmp/cb-r1.json
cp examples/reports/quarterly-payouts.report.md /tmp/cb-r1.md
cp examples/reports/revenue-clean.report.json /tmp/cb-r2.json
cp examples/reports/bomb.report.json /tmp/cb-r3.json
cp examples/reports/encrypted.report.json /tmp/cb-r4.json

bash examples/make-examples.sh > /dev/null

cmp /tmp/cb-hostile-before.xlsm examples/fixtures/quarterly-payouts.xlsm
cmp /tmp/cb-r1.json examples/reports/quarterly-payouts.report.json
cmp /tmp/cb-r1.md examples/reports/quarterly-payouts.report.md
cmp /tmp/cb-r2.json examples/reports/revenue-clean.report.json
cmp /tmp/cb-r3.json examples/reports/bomb.report.json
cmp /tmp/cb-r4.json examples/reports/encrypted.report.json

grep -q '"verdict": "CLEAN"' examples/reports/revenue-clean.report.json
grep -q '"verdict": "QUARANTINE (CRITICAL)"' \
  examples/reports/quarterly-payouts.report.json
grep -q '"refused": true' examples/reports/bomb.report.json
grep -q '"refused": true' examples/reports/encrypted.report.json

echo "replay: byte-identical, controls hold"
