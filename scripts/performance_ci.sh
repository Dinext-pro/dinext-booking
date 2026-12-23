#!/usr/bin/env bash
set -euo pipefail

: "${RUNNER_TEMP:?Run the performance suite in the disposable CI environment}"
: "${GITHUB_WORKSPACE:?}"
: "${FRAPPE_SITE:?}"
: "${GITHUB_ACTIONS:?}"
if [[ "$GITHUB_ACTIONS" != true || "$(pwd -P)" != "$(realpath "$RUNNER_TEMP")/"* ]]; then
  echo "Run from the disposable GitHub Actions bench." >&2
  exit 1
fi
cypress=${1:?Pass the path to the installed Cypress executable}
artifacts="$RUNNER_TEMP/booking-acceptance"
mkdir -p "$artifacts"
private=$(mktemp -d "$RUNNER_TEMP/booking-performance.XXXXXX")
trap 'rm -rf -- "$private"' EXIT

export DINEXT_BOOKING_LOAD_FIXTURE="$private/fixture.json"
export DINEXT_BOOKING_LOAD_REPORT="$artifacts/performance-load.json"
export DINEXT_BOOKING_MAP_REPORT="$artifacts/performance-map.json"
bench --site "$FRAPPE_SITE" execute dinext_booking.tests.performance_fixture.seed
python3 -m venv "$private/locust"
"$private/locust/bin/python" -m pip install --disable-pip-version-check --quiet 'locust==2.32.4'

browser_result=0
xvfb-run -a "$cypress" run --project "$GITHUB_WORKSPACE" --headless --browser electron \
  --config-file "$GITHUB_WORKSPACE/tests/performance/cypress.config.cjs" \
  --reporter junit --reporter-options "mochaFile=$artifacts/performance-browser-[hash].xml" || browser_result=$?

load_result=0
"$private/locust/bin/locust" --locustfile "$GITHUB_WORKSPACE/tests/performance/locustfile.py" \
  --headless --host http://localhost:8000 --users 20 --spawn-rate 5 --run-time 90s --stop-timeout 30 \
  --csv "$artifacts/performance-locust" --loglevel WARNING || load_result=$?

if [[ "$browser_result" -ne 0 || "$load_result" -ne 0 || ! -s "$DINEXT_BOOKING_MAP_REPORT" || ! -s "$DINEXT_BOOKING_LOAD_REPORT" ]]; then
  exit 1
fi
