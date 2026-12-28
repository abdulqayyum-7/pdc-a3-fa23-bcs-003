"""Durable task coordinator for the Deadline Night PDC assignment."""
from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from checker import combine

STUDENT_ID = "FA23-BCS-003"
HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "8000"))
DB_PATH = Path(os.environ.get("DB_PATH", "/data/checker.sqlite3"))
DASHBOARD = Path(__file__).with_name("dashboard.html")
LEASE_SECONDS = 20
DB_LOCK = threading.RLock()


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DB_LOCK, connect() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=FULL")
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                seed INTEGER NOT NULL,
                reports INTEGER NOT NULL,
                status TEXT NOT NULL,
                created_at REAL NOT NULL,
                result TEXT
            );
            CREATE TABLE IF NOT EXISTS tasks (
                job_id TEXT NOT NULL REFERENCES jobs(job_id),
                task_id INTEGER NOT NULL,
                first_row INTEGER NOT NULL,
                last_row INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                lease_owner TEXT,
                lease_node TEXT,
                lease_until REAL,
                result TEXT,
                finished_by TEXT,
                finished_node TEXT,
                PRIMARY KEY (job_id, task_id)
            );
            CREATE INDEX IF NOT EXISTS tasks_ready ON tasks(status, lease_until);
            """
        )


def pair_prefix(reports: int, rows: int) -> int:
    """Number of pairs in outer rows [0, rows)."""
    return rows * (2 * reports - rows - 1) // 2


def task_ranges(reports: int) -> list[tuple[int, int]]:
    if reports < 2:
        return []
    count = min(200, max(20, math.ceil(reports / 40)), reports - 1)
    total = reports * (reports - 1) // 2
    boundaries = [0]
    for k in range(1, count):
        target = total * k / count
        left, right = boundaries[-1] + 1, reports - (count - k)
        while left < right:
            mid = (left + right) // 2
            if pair_prefix(reports, mid) < target:
                left = mid + 1
            else:
                right = mid
        boundaries.append(left)
    boundaries.append(reports - 1)
    return [(a, b) for a, b in zip(boundaries, boundaries[1:]) if a < b]


def finalize(con: sqlite3.Connection, job_id: str) -> None:
    job = con.execute("SELECT status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not job or job["status"] == "done":
        return
    tasks = con.execute(
        "SELECT status, result FROM tasks WHERE job_id=? ORDER BY task_id", (job_id,)
    ).fetchall()
    if all(task["status"] == "done" for task in tasks):
        result = combine([json.loads(task["result"]) for task in tasks])
        con.execute(
            "UPDATE jobs SET status='done', result=? WHERE job_id=?",
            (json.dumps(result, separators=(",", ":")), job_id),
        )


def create_job(seed: int, reports: int) -> str:
    job_id = uuid.uuid4().hex[:12]
    ranges = task_ranges(reports)
    with DB_LOCK, connect() as con:
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "INSERT INTO jobs(job_id,seed,reports,status,created_at) VALUES(?,?,?,'running',?)",
            (job_id, seed, reports, time.time()),
        )
        con.executemany(
            "INSERT INTO tasks(job_id,task_id,first_row,last_row,status) VALUES(?,?,?,?,'pending')",
            [(job_id, i, first, last) for i, (first, last) in enumerate(ranges)],
        )
        finalize(con, job_id)
    return job_id


def job_status(job_id: str) -> dict | None:
    now = time.time()
    with DB_LOCK, connect() as con:
        con.execute("BEGIN IMMEDIATE")
        finalize(con, job_id)
        job = con.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not job:
            return None
        rows = con.execute(
            "SELECT status, finished_by, finished_node FROM tasks WHERE job_id=?", (job_id,)
        ).fetchall()
        helpers: dict[str, dict] = {}
        for row in rows:
            if row["finished_by"]:
                item = helpers.setdefault(row["finished_by"], {"node": row["finished_node"] or "unknown", "tasks": 0})
                item["tasks"] += 1
        return {
            "job_id": job_id,
            "status": job["status"],
            "tasks_done": sum(row["status"] == "done" for row in rows),
            "tasks_total": len(rows),
            "helpers": helpers,
            "result": json.loads(job["result"]) if job["result"] else None,
        }


def lease_task(pod_name: str, node_name: str) -> dict | None:
    now = time.time()
    with DB_LOCK, connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT t.job_id,t.task_id,t.first_row,t.last_row,j.seed,j.reports "
            "FROM tasks t JOIN jobs j ON j.job_id=t.job_id "
            "WHERE j.status='running' AND (t.status='pending' OR (t.status='running' AND t.lease_until<=?)) "
            "ORDER BY j.created_at,t.task_id LIMIT 1",
            (now,),
        ).fetchone()
        if row is None:
            return None
        con.execute(
            "UPDATE tasks SET status='running',lease_owner=?,lease_node=?,lease_until=? "
            "WHERE job_id=? AND task_id=? AND status!='done'",
            (pod_name, node_name, now + LEASE_SECONDS, row["job_id"], row["task_id"]),
        )
        return dict(row)


def finish_task(job_id: str, task_id: int, result: dict, pod_name: str, node_name: str) -> bool:
    with DB_LOCK, connect() as con:
        con.execute("BEGIN IMMEDIATE")
        cur = con.execute(
            "UPDATE tasks SET status='done',result=?,finished_by=?,finished_node=?,lease_until=NULL "
            "WHERE job_id=? AND task_id=? AND status!='done'",
            (json.dumps(result, separators=(",", ":")), pod_name, node_name, job_id, task_id),
        )
        accepted = cur.rowcount == 1
        if accepted:
            finalize(con, job_id)
        return accepted


class Handler(BaseHTTPRequestHandler):
    server_version = "DeadlineNight/1.0"

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)

    def read_json(self):
        size = int(self.headers.get("Content-Length", "0"))
        if size > 1_000_000:
            raise ValueError("request too large")
        raw = self.rfile.read(size)
        return json.loads(raw or b"{}")

    def send_json(self, status: int, body: dict):
        data = json.dumps(body, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            data = DASHBOARD.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif path == "/whoami":
            self.send_json(200, {"student_id": STUDENT_ID})
        elif path.startswith("/jobs/"):
            data = job_status(path.rsplit("/", 1)[-1])
            self.send_json(200 if data else 404, data or {"error": "job not found"})
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            body = self.read_json()
            if path == "/jobs":
                seed, reports = int(body["seed"]), int(body["reports"])
                if reports < 1 or reports > 6000:
                    return self.send_json(400, {"error": "reports must be between 1 and 6000"})
                self.send_json(201, {"job_id": create_job(seed, reports)})
            elif path == "/next":
                pod = str(body.get("pod_name") or body.get("helper") or "unknown-helper")[:253]
                node = str(body.get("node_name") or "unknown")[:253]
                task = lease_task(pod, node)
                self.send_json(200, {"task": task})
            elif path == "/finish":
                task = body["task"]
                accepted = finish_task(
                    str(task["job_id"]), int(task["task_id"]), body["result"],
                    str(body.get("pod_name") or "unknown-helper")[:253],
                    str(body.get("node_name") or "unknown")[:253],
                )
                self.send_json(200, {"accepted": accepted})
            else:
                self.send_json(404, {"error": "not found"})
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            self.send_json(400, {"error": str(exc)})


if __name__ == "__main__":
    init_db()
    print(f"Coordinator for {STUDENT_ID} listening on {HOST}:{PORT}; database={DB_PATH}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
