#!/usr/bin/env bash
set -euo pipefail
: "${RUNNER_TEMP:?Run only in the disposable CI environment}"
: "${GITHUB_WORKSPACE:?}"
artifacts="$RUNNER_TEMP/booking-acceptance"
mkdir -p "$artifacts"
browser_tools="$RUNNER_TEMP/booking-browser"
npm install --prefix "$browser_tools" --no-save --no-package-lock --no-audit --no-fund cypress@13.17.0
bench init --frappe-path https://github.com/Dinext-pro/dinext_platform.git --frappe-branch dinext/main/v15 --skip-redis-config-generation --skip-assets "$RUNNER_TEMP/booking-bench"
cd "$RUNNER_TEMP/booking-bench"
bench set-config -g redis_cache redis://127.0.0.1:6379/0
bench set-config -g redis_queue redis://127.0.0.1:6379/1
bench set-config -g redis_socketio redis://127.0.0.1:6379/2
bench get-app --skip-assets --branch dinext/main/v15 https://github.com/Dinext-pro/dinext_erp.git
bench get-app --skip-assets --branch develop https://github.com/Dinext-pro/dinext-common.git
bench get-app --skip-assets --soft-link "$GITHUB_WORKSPACE"
env/bin/python -m pip install unittest-xml-reporting==3.2.0
{
  git -C apps/frappe rev-parse HEAD
  git -C apps/erpnext rev-parse HEAD
  git -C apps/dinext_common rev-parse HEAD
  git -C apps/dinext_booking rev-parse HEAD
} > "$artifacts/revisions.txt"
bench new-site "$FRAPPE_SITE" --db-host 127.0.0.1 --db-root-username root --db-root-password ci --admin-password ci-admin
bench --site "$FRAPPE_SITE" install-app dinext_booking
bench --site "$FRAPPE_SITE" set-config allow_tests 1 --parse
bench --site "$FRAPPE_SITE" set-config host_name http://localhost:8000
bench use "$FRAPPE_SITE"
bench --site "$FRAPPE_SITE" execute erpnext.setup.utils.before_tests
bench build
bench --site "$FRAPPE_SITE" run-tests --app dinext_booking --skip-test-records --junit-xml-output="$artifacts/server.xml"
bench worker --queue short > "$artifacts/worker.log" 2>&1 &
worker_pid=$!
bench --site "$FRAPPE_SITE" serve --port 8000 --noreload > "$artifacts/web.log" 2>&1 &
web_pid=$!
trap 'kill "$web_pid" "$worker_pid" 2>/dev/null || true' EXIT
for attempt in $(seq 1 50); do
  if curl -fsS --max-time 3 http://localhost:8000/api/method/ping >/dev/null; then break; fi
  sleep 1
done
curl -fsS --max-time 3 http://localhost:8000/api/method/ping >/dev/null
FRAPPE_BENCH="$PWD" DINEXT_BOOKING_SCREENSHOTS="$artifacts/screenshots" xvfb-run -a "$browser_tools/node_modules/.bin/cypress" run \
  --project "$GITHUB_WORKSPACE" --headless --browser electron --config baseUrl=http://localhost:8000 \
  --reporter junit --reporter-options "mochaFile=$artifacts/browser-[hash].xml"

bash "$GITHUB_WORKSPACE/scripts/recovery_ci.sh" > "$artifacts/recovery.log" 2>&1 || {
  tail -80 "$artifacts/recovery.log"
  exit 1
}
