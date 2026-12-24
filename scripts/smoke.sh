#!/usr/bin/env bash
# Smoke test for a running demo (start it with `make demo`). Run it with `make smoke`.
# It talks to the real containers: HTTP for the app, `docker compose exec` for the database.
# It stops at the first failed check. Needs: bash, curl, docker compose, and a .env file.
set -euo pipefail

BASE="${BASE:-http://localhost:8000}"
PASSWORD="$(grep '^DEMO_PASSWORD=' .env | cut -d= -f2-)"

fail() { echo "SMOKE FAIL: $*" >&2; exit 1; }
ok() { echo "ok   $*"; }

status_of() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
sql() { docker compose exec -T db psql -U tier0 -d tier0 -tA -c "$1"; }

# Prints the access token for an account, or nothing when the login is refused.
login() {
  curl -s -X POST "$BASE/auth/login" -H 'Content-Type: application/json' \
    -d "{\"email\":\"$1\",\"password\":\"$2\"}" \
    | sed -n 's/.*"access_token": *"\([^"]*\)".*/\1/p'
}

[ "$(status_of "$BASE/health")" = 200 ] || fail "/health is not 200"
ok "/health"
curl -fsS "$BASE/health/ready" | grep -q '"ready"' || fail "/health/ready: the database does not answer"
ok "/health/ready (database reachable)"

headers="$(curl -fsSI "$BASE/ui/")"
echo "$headers" | grep -qi '^content-security-policy:' || fail "/ui/ has no Content-Security-Policy header"
ok "/ui/ is served with a Content-Security-Policy"

[ "$(status_of "$BASE/runs")" = 401 ] || fail "GET /runs without a token is not 401"
ok "an API call without a token is refused"

[ "$(status_of -X POST "$BASE/auth/login" -H 'Content-Type: application/json' \
  -d '{"email":"alice@demo.local","password":"definitely-wrong"}')" = 401 ] || fail "a wrong password is not 401"
ok "a wrong password is refused"

alice="$(login alice@demo.local "$PASSWORD")"
[ -n "$alice" ] || fail "alice cannot log in (is DEMO_PASSWORD in .env the one used by make seed?)"
ok "alice logs in"

[ -z "$(login erin@demo.local "$PASSWORD")" ] || fail "erin is deactivated but could log in"
ok "the deactivated user erin is refused"

curl -fsS "$BASE/auth/me" -H "Authorization: Bearer $alice" | grep -q 'alice@demo.local' || fail "/auth/me"
ok "/auth/me knows alice"

[ "$(curl -fsS "$BASE/approvals" -H "Authorization: Bearer $alice")" = "[]" ] \
  || fail "an employee sees approvals that are not hers"
ok "alice has nothing to approve"

docs="$(sql "SELECT count(*) FROM documents WHERE status = 'active'")"
chunks="$(sql "SELECT count(*) FROM chunks")"
[ "$docs" -gt 0 ] && [ "$chunks" -gt 0 ] || fail "nothing was ingested (documents=$docs chunks=$chunks)"
ok "ingested: $docs active documents, $chunks chunks"

# The permission rule through the real stack: an HR-only document.
hr_id="$(sql "SELECT id FROM documents WHERE classification = 'hr_confidential' AND status = 'active' ORDER BY id LIMIT 1")"
[ -n "$hr_id" ] || fail "the corpus has no hr_confidential document to test with"
[ "$(status_of "$BASE/documents/$hr_id" -H "Authorization: Bearer $alice")" = 404 ] \
  || fail "alice (employee) can open the HR document $hr_id"
ok "alice gets 404 for the HR-only document"
dave="$(login dave@demo.local "$PASSWORD")"
[ -n "$dave" ] || fail "dave cannot log in"
[ "$(status_of "$BASE/documents/$hr_id" -H "Authorization: Bearer $dave")" = 200 ] \
  || fail "dave (hr) cannot open the HR document $hr_id"
ok "dave (hr) can open it"

echo "SMOKE PASSED"