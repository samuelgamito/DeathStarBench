"""Reconstruct one-request retry pilot runs from saved service logs."""
import argparse
import csv
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "experiment-results" / "runs"
OUT = ROOT / "experiment-results" / "analysis"
FIELDS = "request_id trace_id logical_id attempt attempt_id call_id event event_time status occupancy".split()


def timestamp_ns(value):
    stamp, _, fraction = value.removesuffix("Z").partition(".")
    seconds = int(datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).timestamp())
    return seconds * 1_000_000_000 + int(fraction.ljust(9, "0"))


def read_run(folder):
    path = folder / "services.log"
    if not path.exists():
        raise ValueError("services.log is missing")
    rows = []
    for line in path.read_text(errors="replace").splitlines():
        if not any(label in line for label in ("Frontend /hotels", "Search.Nearby GetRates", "Rate.GetRates experimental slot")):
            continue
        fields = dict(re.findall(r"(\w+)=([^\s]+)", re.sub(r"\x1b\[[0-9;]*m", "", line)))
        row = {key: fields.get(key, "") for key in FIELDS}
        row["run_name"] = folder.name
        row["time_ns"] = timestamp_ns(row["event_time"])
        rows.append(row)
    return sorted(rows, key=lambda item: item["time_ns"])


def analyze(folder):
    rows = read_run(folder)
    request = (folder / "request-id.txt").read_text().strip()
    headers = (folder / "response-headers.txt").read_text(errors="replace")
    returned_ids = re.findall(r"(?im)^x-request-id:[ \t]*(\S+)", headers)
    issues = set()
    selected = [row for row in rows if row["request_id"] == request]
    if returned_ids != [request] or sum(row["event"] == "request" for row in selected) != 1:
        issues.add("request ID does not match response and frontend log")
    traces = {row["trace_id"] for row in selected}
    if len(traces) != 1 or "" in traces:
        issues.add("trace ID missing or inconsistent")
    rpc = [row for row in selected if row["event"] != "request"]
    logical_ids = {row["logical_id"] for row in rpc}
    if len(logical_ids) != 1 or "" in logical_ids:
        issues.add("logical ID missing or inconsistent")

    waiting, active = set(), set()
    for row in rows:
        if row["event"] not in ("arrival", "admission", "release", "canceled"):
            continue
        call_id = row["call_id"]
        if row["event"] == "arrival":
            waiting.add(call_id)
        elif row["event"] in ("admission", "canceled"):
            waiting.discard(call_id)
            if row["event"] == "admission":
                active.add(call_id)
        elif row["event"] == "release":
            active.discard(call_id)
        row["present"] = len(waiting) + len(active)
        row["waiting"] = len(waiting)
        row["reconstructed"] = len(active)
        if row["occupancy"] != str(len(active)) or len(active) > 1:
            issues.add("direct occupancy differs from replay")

    attempts, intervals = [], {}
    numbers = sorted({row["attempt"] for row in rpc})
    for number in numbers:
        group = [row for row in rpc if row["attempt"] == number]
        rate = [row for row in group if row["event"] in ("arrival", "admission", "release", "canceled")]
        search = [row for row in group if row["event"] in ("dispatch", "return")]
        if len(search) != 2 or [row["event"] for row in search] != ["dispatch", "return"]:
            issues.add(f"attempt {number} lacks a Search dispatch/return pair")
            continue
        if len({row["attempt_id"] for row in group}) != 1 or len({row["call_id"] for row in rate}) != 1:
            issues.add(f"attempt {number} has missing or duplicate IDs")
            continue
        if [row["event"] for row in rate] not in (["arrival", "admission", "release"], ["arrival", "canceled"]):
            issues.add(f"attempt {number} has incomplete Rate transitions")
            continue
        times = {row["event"]: row["time_ns"] for row in group}
        intervals[number] = times
        start = times.get("admission", times["arrival"])
        end = times.get("release", times.get("canceled", start))
        attempts.append({
            "run_name": folder.name, "request_id": request, "trace_id": group[0]["trace_id"],
            "logical_id": group[0]["logical_id"], "attempt": number, "attempt_id": group[0]["attempt_id"],
            "call_id": rate[0]["call_id"], "search_status": search[-1]["status"],
            "rate_end": rate[-1]["event"], "rpc_ms": f"{(times['return']-times['dispatch'])/1e6:.6f}",
            "wait_ms": f"{(start-times['arrival'])/1e6:.6f}", "occupancy_ms": f"{(end-start)/1e6:.6f}",
            "after_timeout_ms": f"{max(0,end-times['return'])/1e6:.6f}" if search[-1]["status"] == "DeadlineExceeded" else "",
        })
    if waiting or active:
        issues.add("unmatched Rate transitions")
    if folder.name.startswith("off-") and len(numbers) != 1:
        issues.add("OFF run should have one application attempt")
    if folder.name.startswith("on-") and len(numbers) > 2:
        issues.add("ON run has more than two attempts")

    overlap = retry_gap = ""
    if "1" in intervals and "2" in intervals:
        first, second = intervals["1"], intervals["2"]
        retry_gap = f"{(second['dispatch']-first['return'])/1e6:.6f}"
        if "release" in first and "admission" in second:
            overlap = f"{max(0,min(first['release'],second['admission'])-max(first['admission'],second['arrival']))/1e6:.6f}"

    rate_events = [row for row in selected if row["event"] in ("arrival", "admission", "release", "canceled")]
    occupancy_total = sum(float(item["occupancy_ms"]) for item in attempts)
    summary = {
        "run_name": folder.name, "request_id": request, "trace_id": next(iter(traces), ""),
        "http": (folder / "http.txt").read_text().strip(),
        "attempts": len({row["attempt_id"] for row in rate_events if row["event"] == "arrival"}),
        "peak_present": max((row["present"] for row in rate_events), default=0),
        "peak_waiting": max((row["waiting"] for row in rate_events), default=0),
        "peak_occupancy": max((row["reconstructed"] for row in rate_events), default=0),
        "occupancy_ms": f"{occupancy_total:.6f}", "retry_gap_ms": retry_gap, "overlap_ms": overlap,
        "check": "consistent" if not issues else "indeterminate", "notes": "; ".join(sorted(issues)),
    }
    if issues:
        for key in ("peak_present", "peak_waiting", "peak_occupancy", "occupancy_ms", "retry_gap_ms", "overlap_ms"):
            summary[key] = ""
    origin = min((row["time_ns"] for row in selected), default=0)
    for row in rows:
        row["selected"] = int(row["request_id"] == request)
        row["relative_ms"] = f"{(row['time_ns']-origin)/1e6:.6f}"
    return summary, attempts, rows


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path, default=RUNS)
    args = parser.parse_args()
    folders = sorted(folder for folder in args.source.iterdir()
                     if folder.is_dir() and folder.name.startswith(("off-", "on-")))
    OUT.mkdir(parents=True, exist_ok=True)
    summaries, attempts, timeline = [], [], []
    for folder in folders:
        try:
            summary, per_attempt, events = analyze(folder)
        except (OSError, ValueError) as error:
            summaries.append({"run_name": folder.name, "check": "indeterminate", "notes": str(error)})
            continue
        summaries.append(summary)
        attempts.extend(per_attempt)
        timeline.extend(events)
    write_csv(OUT / "summary.csv", summaries)
    write_csv(OUT / "attempts.csv", attempts)
    write_csv(OUT / "timeline.csv", timeline)
    lines = ["# Rate retry pilot", "", "Times are in milliseconds. The first attempt uses a synthetic hold."]
    columns = ["run_name", "http", "attempts", "peak_present", "peak_waiting", "peak_occupancy", "occupancy_ms", "overlap_ms", "check", "notes"]
    lines += ["", "| Run | HTTP | Attempts | Peak present | Peak waiting | Peak occupancy | Occupancy (ms) | Overlap (ms) | Check | Notes |",
              "|---|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for row in summaries:
        lines.append("| " + " | ".join(str(row.get(key, "")) or "—" for key in columns) + " |")
    lines += ["", "## Attempts", "", "| Run | Attempt | Search status | Rate end | RPC (ms) | Wait (ms) | Occupancy (ms) | After timeout (ms) |",
              "|---|---:|---|---|---:|---:|---:|---:|"]
    for row in attempts:
        lines.append("| " + " | ".join(row[key] or "—" for key in
                      ("run_name", "attempt", "search_status", "rate_end", "rpc_ms", "wait_ms", "occupancy_ms", "after_timeout_ms")) + " |")
    lines += ["", "## Correlation", "", "| Run | Request ID | Trace ID |", "|---|---|---|"]
    for row in summaries:
        lines.append(f"| {row.get('run_name','')} | {row.get('request_id','') or '—'} | {row.get('trace_id','') or '—'} |")
    lines += ["", "Overlap is the time T2 waited while T1 held the slot. Direct occupancy is checked against the event replay.",
              "Residual time uses the Search DeadlineExceeded timestamp. It assumes synchronized service clocks.", ""]
    (OUT / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
