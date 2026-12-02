"""db-writer thread: the only place live results are written to Postgres.

Inference threads call put_*(); those never block. A full queue drops the oldest pending
item. The writer drains the queue in batches (up to BATCH_MAX items or BATCH_WAIT_S),
and writes each batch in one transaction: new runs, then merged sighting upserts, then run
ends (that order keeps the sightings -> runs foreign key valid). If Postgres is down, the
batch is kept and retried every RETRY_S, so live runs keep working and nothing is lost
unless the backlog overflows. Any other error (bad data) drops that batch and is logged.
"""
from __future__ import annotations

import collections
import logging
import threading
import time
from datetime import datetime, timezone

from sqlalchemy.exc import InterfaceError, OperationalError

from ..db import repo
from ..db.engine import session_scope

log = logging.getLogger("kst.db_writer")

MAX_PENDING = 20_000
BATCH_MAX = 500
BATCH_WAIT_S = 0.5
RETRY_S = 2.0


class DbWriter(threading.Thread):
    def __init__(self, max_pending: int = MAX_PENDING):
        super().__init__(daemon=True, name="db-writer")
        self._q: collections.deque = collections.deque()
        self._max = max_pending
        self._cv = threading.Condition()
        self._stop_evt = threading.Event()
        self.dropped = 0
        self.written = 0
        self.last_error: str | None = None
        self.last_ok: float | None = None

    # ---------------------------------------------------------------- producers
    def _put(self, item: tuple) -> None:
        with self._cv:
            if len(self._q) >= self._max:
                self._q.popleft()
                self.dropped += 1
            self._q.append(item)
            self._cv.notify()

    def put_run(self, run: dict) -> None:
        self._put(("run", run))

    def put_sighting(self, rec: dict) -> None:
        self._put(("sighting", repo.to_row(rec)))

    def put_run_end(self, run_id: str, reason: str | None,
                    ended_at: datetime | None = None) -> None:
        self._put(("end", (run_id, ended_at or datetime.now(timezone.utc), reason)))

    @property
    def pending(self) -> int:
        return len(self._q)

    # ---------------------------------------------------------------- lifecycle
    def stop(self, timeout: float = 5.0) -> None:
        """Flush what is queued (best effort), then stop."""
        self._stop_evt.set()
        with self._cv:
            self._cv.notify()
        self.join(timeout)

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait until the queue is empty (tests, shutdown)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not self._q and not self._busy:
                return True
            time.sleep(0.05)
        return False

    _busy = False

    def run(self) -> None:
        batch: list[tuple] = []
        while True:
            with self._cv:
                if not self._q and not batch and not self._stop_evt.is_set():
                    self._cv.wait(BATCH_WAIT_S)
                deadline = time.monotonic() + BATCH_WAIT_S
                while len(batch) < BATCH_MAX:
                    if self._q:
                        batch.append(self._q.popleft())
                        continue
                    left = deadline - time.monotonic()
                    if left <= 0 or self._stop_evt.is_set() or not batch:
                        break
                    self._cv.wait(left)
                self._busy = bool(batch)
            if batch:
                if self._write(batch):
                    batch = []
                elif self._stop_evt.wait(RETRY_S):
                    self._write(batch)            # last try on shutdown
                    batch = []
            self._busy = bool(batch)
            if self._stop_evt.is_set() and not self._q and not batch:
                return

    def _write(self, batch: list[tuple]) -> bool:
        runs = [v for k, v in batch if k == "run"]
        rows = [v for k, v in batch if k == "sighting"]
        ends = [v for k, v in batch if k == "end"]
        try:
            with session_scope() as s:
                repo.insert_runs(s, runs)
                n = repo.upsert_sightings(s, rows)
                for run_id, at, reason in ends:
                    repo.end_run(s, run_id, at, reason)
            self.written += n
            self.last_ok = time.time()
            if self.last_error:
                log.info("database reachable again; wrote %d queued items", len(batch))
            self.last_error = None
            return True
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
            if not isinstance(e, (OperationalError, InterfaceError)):
                # bad data, not an outage: retrying would block every later write
                log.error("db write failed, dropping %d items: %s", len(batch), msg)
                self.dropped += len(batch)
                self.last_error = msg
                return True
            if msg != self.last_error:
                log.warning("db write failed (%d items kept, retrying): %s", len(batch), msg)
            self.last_error = msg
            return False

    def status(self) -> dict:
        return {"pending": self.pending, "written": self.written, "dropped": self.dropped,
                "last_error": self.last_error}
