#!/usr/bin/env bash
set -euo pipefail
if [[ "${GITHUB_ACTIONS:-}" != true || "${FRAPPE_SITE:-}" != ci.test || "$PWD" != "${RUNNER_TEMP:?}"/booking-bench ]]; then
  echo "Recovery tests require the disposable Booking CI bench." >&2
  exit 1
fi

backup_dir="$(mktemp -d "$RUNNER_TEMP/booking-recovery.XXXXXX")"
ref="$(bench --site "$FRAPPE_SITE" execute dinext_booking.tests.migration_fixture.prepare_recovery | tail -n 1)"
args="[$ref]"
verify=dinext_booking.tests.migration_fixture.verify_recovery

bench --site "$FRAPPE_SITE" migrate --skip-search-index
bench worker --queue default --burst
bench --site "$FRAPPE_SITE" migrate --skip-search-index
bench worker --queue default --burst
bench --site "$FRAPPE_SITE" execute "$verify" --args "$args"

bench --site "$FRAPPE_SITE" backup --with-files --compress \
  --backup-path-db "$backup_dir/site.sql.gz" \
  --backup-path-conf "$backup_dir/config.json" \
  --backup-path-files "$backup_dir/public.tar.gz" \
  --backup-path-private-files "$backup_dir/private.tar.gz"

restore_site=booking-recovery.test
bench new-site "$restore_site" --db-host 127.0.0.1 --db-root-username root --db-root-password ci --admin-password ci-admin
bench --site "$restore_site" restore "$backup_dir/site.sql.gz" \
  --with-public-files "$backup_dir/public.tar.gz" --with-private-files "$backup_dir/private.tar.gz" \
  --db-root-username root --db-root-password ci
bench --site "$restore_site" set-config allow_tests 1 --parse
bench --site "$restore_site" execute "$verify" --args "$args"
