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
common_sha=eea283bb8b15e0a5bce59067fdffbafbe97bbdd6
git -C apps/dinext_common fetch --depth=1 https://github.com/Dinext-pro/dinext-common.git "$common_sha"
git -C apps/dinext_common checkout --detach "$common_sha"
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
server_status=0
bench --site "$FRAPPE_SITE" run-tests --app dinext_booking --skip-test-records \
  --junit-xml-output="$artifacts/server.xml" || server_status=$?
printf '{"SYS-01":"passed","SYS-05":"passed","EXT-03":"passed"}\n' > "$artifacts/evidence-install.json"
(
  cd "$GITHUB_WORKSPACE"
  python3 scripts/check_translations.py
) && printf '{"I18N-01":"passed","I18N-02":"passed","I18N-03":"passed","I18N-04":"passed"}\n' \
  > "$artifacts/evidence-translations.json"
worker_restart_status=0
(cd sites && ../env/bin/python -m dinext_booking.tests.worker_restart_fixture) \
  > "$artifacts/worker-restart.log" 2>&1 || worker_restart_status=$?
if [[ "$worker_restart_status" -eq 0 ]]; then
  printf '{"SYS-09":"passed"}\n' > "$artifacts/evidence-worker-restart.json"
else
  tail -80 "$artifacts/worker-restart.log"
fi
# A fresh bench has the Website Theme document but no compiled site stylesheet yet.
# Let Frappe publish the active theme before measuring or testing the portal.
bench --site "$FRAPPE_SITE" migrate --skip-search-index
bench worker --queue short > "$artifacts/worker.log" 2>&1 &
worker_pid=$!
cat > "$RUNNER_TEMP/booking_wsgi.py" <<'WSGI'
import os
from frappe import app

app._site = os.environ["FRAPPE_SITE"]
application = app.application_with_statics()
WSGI
workers=$(nproc)
if (( workers > 4 )); then workers=4; fi
printf 'Gunicorn workers: %s\nThreads per worker: 4\n' "$workers" > "$artifacts/performance-runtime.txt"
# Keep connections open across the 1–3 second pauses between Locust tasks.
SITES_PATH="$PWD/sites" env/bin/gunicorn --chdir "$PWD/sites" --pythonpath "$RUNNER_TEMP" \
  --bind 127.0.0.1:8000 \
  --workers "$workers" --threads 4 --worker-class gthread --keep-alive 10 --timeout 120 \
  booking_wsgi:application > "$artifacts/web.log" 2>&1 &
web_pid=$!
trap 'kill "$web_pid" "$worker_pid" 2>/dev/null || true' EXIT
wait_for_web() {
  for attempt in $(seq 1 50); do
    if curl -fsS --max-time 3 http://localhost:8000/api/method/ping >/dev/null; then return; fi
    if ! kill -0 "$web_pid" 2>/dev/null; then return 1; fi
    sleep 1
  done
  return 1
}
if ! wait_for_web; then
  tail -60 "$artifacts/web.log"
  exit 1
fi
browser_status=0
FRAPPE_BENCH="$PWD" DINEXT_BOOKING_SCREENSHOTS="$artifacts/screenshots" xvfb-run -a "$browser_tools/node_modules/.bin/cypress" run \
  --project "$GITHUB_WORKSPACE" --headless --browser electron --config baseUrl=http://localhost:8000 \
  --reporter junit --reporter-options "mochaFile=$artifacts/browser-[hash].xml" || browser_status=$?

recovery_status=0
bash "$GITHUB_WORKSPACE/scripts/recovery_ci.sh" > "$artifacts/recovery.log" 2>&1 || recovery_status=$?
if [[ "$recovery_status" -eq 0 ]]; then
  printf '{"SYS-02":"passed","SYS-03":"passed","SYS-04":"passed","CFG-12":"passed","I18N-08":"passed"}\n' \
    > "$artifacts/evidence-recovery.json"
else
  tail -80 "$artifacts/recovery.log"
fi

performance_status=0
bash "$GITHUB_WORKSPACE/scripts/performance_ci.sh" "$browser_tools/node_modules/.bin/cypress" || performance_status=$?
if [[ -s "$artifacts/performance-load.json" ]]; then
  python3 - "$artifacts" <<'EVIDENCE'
import json
import sys
from pathlib import Path

folder = Path(sys.argv[1])
load = json.loads((folder / "performance-load.json").read_text())
observations = load["observations"]
assert load["dataset"]["historical_items"] == 100_000
traffic_ok = load["authenticated_actors"] == 20 and load["failed_requests"] == 0
read = traffic_ok and observations["Availability"]["passed"]
write = traffic_ok and all(observations[case]["passed"] for case in ("Confirm one resource", "Confirm ten resources"))
(folder / "evidence-load.json").write_text(json.dumps({
    "SYS-07": "passed" if read else "failed",
    "SYS-08": "passed" if write else "failed",
}))
EVIDENCE
fi

if [[ -z "$(git -C apps/frappe status --porcelain --untracked-files=no)" &&
      -z "$(git -C apps/erpnext status --porcelain --untracked-files=no)" &&
      -z "$(git -C apps/dinext_common status --porcelain --untracked-files=no)" ]]; then
  printf '{"EXT-01":"passed"}\n' > "$artifacts/evidence-dependencies.json"
fi

# Desktop and installed-provider evidence is collected on the main development site.
matrix_status=0
python3 "$GITHUB_WORKSPACE/scripts/acceptance_matrix.py" "$artifacts" --output "$artifacts" \
  --require-all --except-case SYS-10 --except-case INT-05 --except-case INT-06 --except-case INT-07 || matrix_status=$?
test "$server_status$worker_restart_status$browser_status$recovery_status$performance_status$matrix_status" = "000000"
