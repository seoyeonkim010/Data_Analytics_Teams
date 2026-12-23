"""SQLite checkpoints: one durable result per logical task, atomic claims, ordered events."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


def unpack(row):
    if row is None:
        return None
    item = dict(row)
    for key in ("request", "payload", "result", "data"):
        if key in item and item[key] is not None:
            item[key] = json.loads(item[key])
    return item


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS runs (
              id TEXT PRIMARY KEY, request TEXT NOT NULL, status TEXT NOT NULL,
              phase TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, error TEXT);
            CREATE TABLE IF NOT EXISTS tasks (
              id TEXT PRIMARY KEY, run_id TEXT NOT NULL, task_key TEXT NOT NULL,
              kind TEXT NOT NULL, title TEXT NOT NULL, agent TEXT NOT NULL,
              status TEXT NOT NULL, payload TEXT NOT NULL, result TEXT, error TEXT,
              attempts INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL,
              UNIQUE(run_id, task_key));
            CREATE TABLE IF NOT EXISTS events (
              id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
              agent TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL,
              data TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS task_run ON tasks(run_id);
            CREATE INDEX IF NOT EXISTS event_run ON events(run_id,id);
            CREATE TABLE IF NOT EXISTS delegation_batches (
              run_id TEXT NOT NULL, sequence INTEGER NOT NULL,
              specs TEXT NOT NULL, rationale TEXT NOT NULL, created_at TEXT NOT NULL,
              PRIMARY KEY(run_id,sequence));
            CREATE TABLE IF NOT EXISTS usage_tracking (
              run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, prior_attempts INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS model_calls (
              id TEXT PRIMARY KEY, run_id TEXT NOT NULL, task_id TEXT, attempt INTEGER NOT NULL,
              agent TEXT NOT NULL, model TEXT NOT NULL, phase TEXT NOT NULL,
              status TEXT NOT NULL, response_id TEXT, input_tokens INTEGER,
              cached_tokens INTEGER, cache_write_tokens INTEGER, output_tokens INTEGER,
              reasoning_tokens INTEGER, cost_usd TEXT, pricing TEXT,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS call_run ON model_calls(run_id,created_at);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def create_run(self, request):
        run_id = uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)", (run_id, json.dumps(request), "queued", "Preparing workspace", now(), now(), None))
        self.event(run_id, "main", "status", "Investigation queued")
        return run_id

    def run(self, run_id):
        with self.connect() as db:
            return unpack(db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())

    def runs(self):
        with self.connect() as db:
            return [unpack(r) for r in db.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT 50")]

    def set_run(self, run_id, status, phase, error=None):
        with self.connect() as db:
            db.execute("UPDATE runs SET status=?,phase=?,error=?,updated_at=? WHERE id=?", (status, phase, error, now(), run_id))

    def ensure_task(self, run_id, key, kind, title, agent, payload):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO tasks (id,run_id,task_key,kind,title,agent,status,payload,updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (uuid4().hex, run_id, key, kind, title, agent, "pending", json.dumps(payload), now()))
            return unpack(db.execute("SELECT * FROM tasks WHERE run_id=? AND task_key=?", (run_id, key)).fetchone())

    def task(self, task_id):
        with self.connect() as db:
            return unpack(db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())

    def tasks(self, run_id):
        with self.connect() as db:
            return [unpack(r) for r in db.execute("SELECT * FROM tasks WHERE run_id=? ORDER BY rowid", (run_id,))]

    def claim(self, task_id):
        with self.connect() as db:
            return db.execute("UPDATE tasks SET status='running',attempts=attempts+1,error=NULL,updated_at=? WHERE id=? AND status='pending'", (now(), task_id)).rowcount == 1

    def delegation_batches(self, run_id):
        with self.connect() as db:
            return [{**dict(row), "specs": json.loads(row["specs"])} for row in
                db.execute("SELECT * FROM delegation_batches WHERE run_id=? ORDER BY sequence", (run_id,))]

    def add_delegation_batch(self, run_id, specs, rationale):
        # Commit accepted work before creating/executing children. A restart can
        # reconstruct a batch even if none of its task rows were created yet.
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            sequence = db.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM delegation_batches WHERE run_id=?", (run_id,)).fetchone()[0]
            db.execute("INSERT INTO delegation_batches VALUES (?,?,?,?,?)",
                (run_id, sequence, json.dumps(specs), rationale, now()))
        return self.delegation_batches(run_id)[-1]

    def complete(self, task_id, result):
        with self.connect() as db:
            changed = db.execute("UPDATE tasks SET status='completed',result=?,updated_at=? WHERE id=? AND status='running'", (json.dumps(result), now(), task_id)).rowcount
            if changed != 1:
                raise RuntimeError("Only a claimed task may be completed")

    def fail(self, task_id, error):
        with self.connect() as db:
            db.execute("UPDATE tasks SET status='failed',error=?,updated_at=? WHERE id=? AND status='running'", (error, now(), task_id))

    def reset_unfinished(self, run_id):
        with self.connect() as db:
            db.execute("UPDATE tasks SET status='pending',error=NULL,updated_at=? WHERE run_id=? AND status IN ('failed','running')", (now(), run_id))

    def recover(self):
        with self.connect() as db:
            db.execute("UPDATE runs SET status='interrupted',phase='Server restarted — resume to continue',updated_at=? WHERE status IN ('running','queued')", (now(),))
            db.execute("UPDATE tasks SET status='pending',updated_at=? WHERE status='running'", (now(),))
            db.execute("UPDATE model_calls SET status='interrupted',updated_at=? WHERE status='in_progress'", (now(),))

    def enable_usage_tracking(self, run_id):
        with self.connect() as db:
            attempts = db.execute("SELECT COALESCE(SUM(attempts),0) FROM tasks WHERE run_id=?", (run_id,)).fetchone()[0]
            db.execute("INSERT OR IGNORE INTO usage_tracking VALUES (?,?,?)", (run_id, now(), attempts))

    def start_call(self, run_id, task_id, attempt, agent, model, phase):
        call_id = uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO model_calls (id,run_id,task_id,attempt,agent,model,phase,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (call_id, run_id, task_id, attempt, agent, model, phase, "in_progress", now(), now()))
        return call_id

    def finish_call(self, call_id, *, response_id, tokens, cost, pricing):
        with self.connect() as db:
            db.execute("UPDATE model_calls SET status=?,response_id=?,input_tokens=?,cached_tokens=?,cache_write_tokens=?,output_tokens=?,reasoning_tokens=?,cost_usd=?,pricing=?,updated_at=? WHERE id=? AND status='in_progress'",
                ("reported" if tokens is not None else "unavailable", response_id,
                    *(tokens or [None] * 5), cost, json.dumps(pricing) if pricing else None, now(), call_id))

    def interrupt_call(self, call_id, status):
        with self.connect() as db:
            db.execute("UPDATE model_calls SET status=?,updated_at=? WHERE id=? AND status='in_progress'", (status, now(), call_id))

    def usage_summary(self, run_id, include_calls=False):
        from .usage import summarize
        with self.connect() as db:
            calls = [dict(r) for r in db.execute("SELECT c.*,t.title AS task_title,t.status AS task_status FROM model_calls c LEFT JOIN tasks t ON t.id=c.task_id WHERE c.run_id=? ORDER BY c.created_at,c.id", (run_id,))]
            tracking = db.execute("SELECT * FROM usage_tracking WHERE run_id=?", (run_id,)).fetchone()
        return summarize(self.run(run_id), self.tasks(run_id), calls, dict(tracking) if tracking else None, include_calls)

    def event(self, run_id, agent, kind, message, data=None):
        with self.connect() as db:
            db.execute("INSERT INTO events (run_id,agent,kind,message,data,created_at) VALUES (?,?,?,?,?,?)", (run_id, agent, kind, message[:2000], json.dumps(data or {}), now()))

    def events(self, run_id, after=0):
        with self.connect() as db:
            return [unpack(r) for r in db.execute("SELECT * FROM events WHERE run_id=? AND id>? ORDER BY id LIMIT 500", (run_id, after))]
