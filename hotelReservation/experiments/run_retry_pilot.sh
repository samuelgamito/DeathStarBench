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
request_count=20
# Save previous logs. Newly created containers start with fresh logs.
"${compose[@]}" logs --no-color frontend search rate > "$out/previous-logs.log"
"${compose[@]}" up -d --build --force-recreate --no-deps frontend search rate
sleep 5

# Send 20 concurrent HTTP requests. Each request has its own correlation ID.
mkdir -p "$out/requests"
pids=()
request_dirs=()
curl_status=0

for ((index=1; index<=request_count; index++)); do
    request_id=$(uuidgen)
    request_dir=$(printf '%s/requests/request-%02d' "$out" "$index")
    mkdir -p "$request_dir"
    printf '%s\n' "$request_id" > "$request_dir/request-id.txt"
    printf '%s\n' "$request_id" >> "$out/request-ids.txt"
    request_dirs+=("$request_dir")

    curl -q --silent --show-error --retry 0 --max-time 15 \
        --header "X-Request-ID: $request_id" \
        --dump-header "$request_dir/response-headers.txt" \
        --get 'http://127.0.0.1:5001/hotels' \
        --data-urlencode 'inDate=2015-04-09' \
        --data-urlencode 'outDate=2015-04-10' \
        --data-urlencode 'lat=37.7835' \
        --data-urlencode 'lon=-122.41' \
        --output "$request_dir/response.txt" \
        --write-out 'HTTP %{http_code} in %{time_total}s\n' > "$request_dir/http.txt" &
    pids+=("$!")
done

for pid in "${pids[@]}"; do
    if ! wait "$pid"; then
        curl_status=1
    fi
done

for ((index=0; index<request_count; index++)); do
    printf 'Request %02d: %s\n' "$((index+1))" "$(cat "${request_dirs[index]}/http.txt")"
done

# Give Rate time to emit release events, then preserve the complete batch logs.
sleep 2
"${compose[@]}" logs --no-color --timestamps frontend search rate > "$out/services.log"

# Keep only log lines correlated with this batch while retaining services.log intact.
sed -E $'s/\033\\[[0-9;]*m//g' "$out/services.log" |
    awk -v ids_file="$out/request-ids.txt" '
    BEGIN {
        while ((getline id < ids_file) > 0) request_ids["request_id=" id]=1
        close(ids_file)
    }
    {
        for (i=1; i<=NF; i++) {
            if ($i in request_ids) {
                print
                next
            }
        }
    }' > "$out/events.log"

# Give each request a view of the full shared timeline for per-request analysis.
for request_dir in "$out"/requests/request-*; do
    ln -sf ../../services.log "$request_dir/services.log"
done

awk '
function value(key,    i,pair) {
    for (i=1; i<=NF; i++) {
        if (index($i,key "=")==1) return substr($i,length(key)+2)
    }
    return ""
}
/Rate.GetRates experimental slot/ {
    event=value("event")
    logical=value("logical_id")
    attempt=value("attempt_id")
    occupancy=value("occupancy")+0
    if (occupancy>peak_occupancy) peak_occupancy=occupancy
    if (event=="arrival") {
        arrivals++
        if (!(logical SUBSEP attempt in seen_attempts)) {
            seen_attempts[logical SUBSEP attempt]=1
            attempts++
        }
    } else if (event=="admission") admissions++
    else if (event=="canceled") cancellations++
    else if (event=="release") releases++
}
END {
    printf "Rate arrivals: %d\nDistinct attempts: %d\nAdmissions: %d\nCanceled waiters: %d\nReleases: %d\nPeak direct occupancy: %d\n",
        arrivals,attempts,admissions,cancellations,releases,peak_occupancy
    if (!arrivals) print "Indeterminate: no correlated Rate arrivals."
}' "$out/events.log"
exit "$curl_status"
