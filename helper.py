"""Long-running worker that leases durable comparison tasks from the coordinator."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from checker import compare, fingerprints
from corpus import make_reports

COORDINATOR = os.environ.get("COORDINATOR_URL", "http://127.0.0.1:8000").rstrip("/")
POD_NAME = os.environ.get("POD_NAME", "helper-local")
NODE_NAME = os.environ.get("NODE_NAME", "local")
TIMEOUT = 30
_cache_key = None
_cache_prints = None


def request(path: str, body: dict) -> dict:
    data = json.dumps(body, separators=(",", ":")).encode()
    req = urllib.request.Request(
        COORDINATOR + path, data=data,
        headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
        return json.loads(response.read())


def get_prints(seed: int, reports: int):
    global _cache_key, _cache_prints
    key = (seed, reports)
    if key != _cache_key:
        _cache_prints = [fingerprints(report) for report in make_reports(seed, reports)]
        _cache_key = key
    return _cache_prints


def run_once() -> bool:
    assignment = request("/next", {"pod_name": POD_NAME, "node_name": NODE_NAME}).get("task")
    if not assignment:
        return False
    prints = get_prints(int(assignment["seed"]), int(assignment["reports"]))
    result = compare(prints, int(assignment["first_row"]), int(assignment["last_row"]))
    request("/finish", {
        "task": {"job_id": assignment["job_id"], "task_id": assignment["task_id"]},
        "result": result,
        "pod_name": POD_NAME,
        "node_name": NODE_NAME,
    })
    print(
        f"{POD_NAME} on {NODE_NAME}: job={assignment['job_id']} task={assignment['task_id']} "
        f"rows=[{assignment['first_row']},{assignment['last_row']}) pairs={result['compared']}",
        flush=True,
    )
    return True


def main():
    delay = 1
    while True:
        try:
            if run_once():
                delay = 1
            else:
                time.sleep(1)
                delay = 1
        except (OSError, urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            print(f"coordinator unavailable ({exc}); retrying in {delay}s", flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 10)


if __name__ == "__main__":
    main()
