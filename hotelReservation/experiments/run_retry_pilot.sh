#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || ( $1 != on && $1 != off ) ]]; then
    echo "Usage: $0 off|on" >&2
    exit 2
fi
cd "$(dirname "$0")/.."
mode=$1
export RATE_MAX_RETRIES=0
if [[ $mode == on ]]; then
    export RATE_MAX_RETRIES=1
fi
export RATE_EXPERIMENTAL_SLOT=1
export RATE_ATTEMPT_TIMEOUT=500ms
export RATE_FIRST_HOLD=700ms

if command -v docker-compose >/dev/null; then
    compose=(docker-compose)
else
    compose=(docker compose)
fi

mkdir -p experiment-results/runs
out=$(mktemp -d "experiment-results/runs/$mode-$(date +%Y%m%d-%H%M%S)-XXXXXX")
echo "Results: $out"
request_id=$(uuidgen)
echo "$request_id" > "$out/request-id.txt"
echo "X-Request-ID: $request_id"

# Save previous logs. Newly created containers start with fresh logs.
"${compose[@]}" logs --no-color frontend search rate > "$out/previous-logs.log"
"${compose[@]}" up -d --build --force-recreate --no-deps frontend search rate
sleep 5

# Send one HTTP request. Only Search may retry the application call to Rate.
curl_status=0
curl -q --silent --show-error --retry 0 --max-time 15 \
    --header "X-Request-ID: $request_id" --dump-header "$out/response-headers.txt" \
    --get 'http://127.0.0.1:5001/hotels' \
    --data-urlencode 'inDate=2015-04-09' \
    --data-urlencode 'outDate=2015-04-10' \
    --data-urlencode 'lat=37.7835' \
    --data-urlencode 'lon=-122.41' \
    --output "$out/response.txt" \
    --write-out 'HTTP %{http_code} in %{time_total}s\n' > "$out/http.txt" || curl_status=$?
cat "$out/http.txt"

# Rate may release the slot after the HTTP response.
sleep 2
"${compose[@]}" logs --no-color --timestamps frontend search rate > "$out/services.log"

# Go ConsoleWriter may emit ANSI codes even when Compose --no-color is set.
sed -E $'s/\033\\[[0-9;]*m//g' "$out/services.log" |
    awk -v key="request_id=$request_id" '{ for (i=1; i<=NF; i++) if ($i == key) {print; next} }' |
    tee "$out/events.log"

awk '
/Rate\.GetRates experimental slot/ && /event=arrival/ {
    logical = attempt = ""
    for (i=1; i<=NF; i++) {
        if ($i ~ /^logical_id=/) logical=$i
        if ($i ~ /^attempt_id=/) attempt=$i
    }
    if (logical && attempt) {
        total++
        arrivals[logical]++
        if (!seen[logical,attempt]++) distinct[logical]++
    }
}
END {
    for (id in arrivals)
        print id, "arrivals=" arrivals[id], "distinct_attempts=" distinct[id]
    if (!total) print "Indeterminate: no correlated arrival at Rate."
}' "$out/events.log"
exit "$curl_status"
