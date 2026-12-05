#!/usr/bin/env bash
# Disposable PostgreSQL CI container only. Never use against a hosted database.
set -euo pipefail
: "${PG_CONTAINER:?Disposable CI container required}"
sql() {
  docker exec "$PG_CONTAINER" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d correction_review -c "$1"
}
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
visitor="$(printf 'c%.0s' {1..32})"
token="$(printf 'd%.0s' {1..64})"
retained="array[repeat('1',64),repeat('2',64),repeat('3',64),repeat('4',64)]"
rejected="array[repeat('5',64),repeat('6',64)]"
replacement="$retained || array[repeat('7',64),repeat('8',64)]"
run_parallel() {
  local phase="$1"
  shift
  local pids=()
  for i in $(seq 1 16); do
    (sql "set role service_role; $*" > "$tmp/$phase-$i") &
    pids+=("$!")
  done
  for pid in "${pids[@]}"; do wait "$pid"; done
  local winners
  winners="$(awk '$0=="t"{n++} END{print n+0}' "$tmp/$phase-"*)"
  local losers
  losers="$(awk '$0=="f"{n++} END{print n+0}' "$tmp/$phase-"*)"
  test "$winners" = 1
  test "$losers" = 15
  echo "$phase: $winners winner, $losers rejected"
}
run_parallel reserve "select allowed from public.reserve_board_correction_case('$visitor',gen_random_uuid());"
claim="$(sql "select claim_id from board_correction_private.reservations where visitor_hash='$visitor';")"
test -n "$claim"
run_parallel issue "select public.issue_board_correction_receipt('$claim','$visitor','$token',$retained,$rejected) is not null;"
run_parallel redeem "select public.redeem_board_correction_receipt('$visitor','$token',$replacement);"
test "$(sql "select board_count from public.board_sense_public_daily_usage where visitor_hash='$visitor';")" = 1
test "$(sql "select count(*) from board_correction_private.reservations where visitor_hash='$visitor' and consumed_at is not null;")" = 1
echo "Concurrent original claim, issue and redemption verified; daily count remains one."
