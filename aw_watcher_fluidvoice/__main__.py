import argparse
import http.client
import json
import logging
import math
import os
import socket
import sqlite3
import time
from collections.abc import Iterable
from contextlib import closing
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from .history import PREFERENCES_DIR, SUPPORT_DIR, history

CLIENT = "aw-watcher-fluidvoice"
log = logging.getLogger(CLIENT)


class ActivityWatch:
    def __init__(self, port: int):
        self.port = port
        self.hostname = socket.gethostname()
        self.headers = {"Content-Type": "application/json"}
        if key := os.environ.get("AW_API_KEY"):
            self.headers["Authorization"] = f"Bearer {key}"

    def request(self, method: str, path: str, body: bytes | None = None, *, statuses=(200,)) -> bytes:
        # A literal loopback address and HTTPConnection avoid proxies and redirects.
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)) as conn:
            conn.request(method, path, body, self.headers)
            with conn.getresponse() as response:
                if response.status not in statuses:
                    raise OSError(f"ActivityWatch {method} {path}: HTTP {response.status}")
                return response.read()

    def sync(self, kind: str, events: dict[str, dict]) -> tuple[int, int]:
        bucket_id = quote(f"{CLIENT}-{kind}_{self.hostname}", safe="")
        bucket = f"/api/0/buckets/{bucket_id}"
        self.request("POST", bucket, encode({
            "client": CLIENT, "hostname": self.hostname, "type": f"app.fluidvoice.{kind}",
        }), statuses=(200, 304))
        endpoint = f"{bucket}/events"
        existing = {}
        for old in json.loads(self.request("GET", endpoint)):
            if source_id := old["data"].get("fluidvoice_id"):
                existing[source_id] = old
        inserted = updated = 0
        batch = []
        size = 2  # JSON array brackets
        for source_id, event in events.items():
            old = existing.get(source_id)
            if old is None:
                inserted += 1
            elif same_event(old, event):
                continue
            else:
                updated += 1
                event = {**event, "id": old["id"]}
            payload = encode(event)
            if batch and (len(batch) >= 100 or size + len(payload) + 1 > 512 * 1024):
                self.request("POST", endpoint, b"[" + b",".join(batch) + b"]")
                batch.clear()
                size = 2
            batch.append(payload)
            size += len(payload) + 1
        if batch:
            self.request("POST", endpoint, b"[" + b",".join(batch) + b"]")
        return inserted, updated


def encode(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def same_event(old: dict, event: dict) -> bool:
    return (
        old["data"] == event["data"]
        and old["duration"] == event["duration"]
        and datetime.fromisoformat(old["timestamp"]) == datetime.fromisoformat(event["timestamp"])
    )


def sync_history(client: ActivityWatch, sources: Iterable[tuple[str, Iterable[dict]]], previous: dict) -> bool:
    succeeded = True
    for kind, rows in sources:
        try:
            # SQLite takes precedence over legacy dictation history for the same UUID.
            events = {row["data"]["fluidvoice_id"]: row for row in rows}
            if events and events != previous.get(kind):
                inserted, updated = client.sync(kind, events)
                log.info("%s: %d new, %d updated (%d available in FluidVoice)", kind, inserted, updated, len(events))
            elif not events and previous.get(kind) != events:
                log.info("%s: no saved events in FluidVoice", kind)
            previous[kind] = events
        except (OSError, sqlite3.Error, http.client.HTTPException) as exc:
            log.error("%s: %s", kind, exc)
            succeeded = False
    return succeeded


def main() -> int:
    parser = argparse.ArgumentParser(description="Import FluidVoice speech history into local ActivityWatch.")
    parser.add_argument("--once", action="store_true", help="backfill once and exit")
    parser.add_argument("--interval", type=float, default=60, metavar="SECONDS", help="polling interval (default: 60)")
    parser.add_argument("--port", type=int, default=5600, help="local ActivityWatch port (default: 5600)")
    parser.add_argument("--fluidvoice-dir", type=Path, default=SUPPORT_DIR, help="FluidVoice Application Support directory")
    parser.add_argument("--preferences-dir", type=Path, default=PREFERENCES_DIR, help="directory containing FluidVoice preference plists")
    args = parser.parse_args()
    if not math.isfinite(args.interval) or args.interval <= 0:
        parser.error("--interval must be finite and positive")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    client = ActivityWatch(args.port)
    previous = {}
    try:
        while True:
            try:
                sources = history(args.fluidvoice_dir.expanduser().resolve(), args.preferences_dir.expanduser())
                succeeded = sync_history(client, sources, previous)
            except FileNotFoundError as exc:
                log.error("%s", exc)
                succeeded = False
            if args.once:
                return 0 if succeeded else 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
