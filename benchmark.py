"""Small local scenario measurement. Disposable DB, independent requests via HTTP."""

import json
import math
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import httpx

root = Path(__file__).parent
title = (root / "name.txt").read_text().strip()
with tempfile.TemporaryDirectory() as t:
    with closing(socket.socket()) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, "manage.py", "demo", "--port", str(port)],
        env=dict(
            os.environ, DB_PATH=t + "/test.db", PUBLIC_ORIGIN="", SECURE_COOKIE="0"
        ),
        cwd=root,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}", timeout=30, trust_env=False
        ) as client:
            for i in range(200):
                try:
                    client.get("/health").raise_for_status()
                    break
                except httpx.TransportError:
                    time.sleep(0.1)
            client.post("/auth", json=dict(guest=True)).raise_for_status()

            def exercise(i):
                start = time.perf_counter()
                j = (
                    client.post("/api", json=dict(action="turn", text="earliest"))
                    .raise_for_status()
                    .json()
                )
                assert j["stage"] == "name"
                return (time.perf_counter() - start) * 1000

            exercise(0)
            n = 80
            concurrency = 6
            start = time.perf_counter()
            with ThreadPoolExecutor(concurrency) as pool:
                results = sorted(pool.map(exercise, range(n)))
            elapsed = time.perf_counter() - start
            print(
                json.dumps(
                    dict(
                        app=title,
                        scenarios=len(results),
                        concurrency=concurrency,
                        total_s=round(elapsed, 2),
                        median_ms=round(statistics.median(results), 2),
                        p95_ms=round(results[math.ceil(n * 0.95) - 1], 2),
                        max_ms=round(max(results), 2),
                    ),
                    indent=2,
                )
            )
    finally:
        proc.terminate()
        proc.wait()
