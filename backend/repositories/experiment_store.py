import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from ..schemas.experiments import PlanConfirmation


class ExperimentStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        with closing(self._connect()) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS confirmed_experiment_plans (
                    plan_id TEXT PRIMARY KEY,
                    experiment_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    source_session_id TEXT,
                    request_id TEXT UNIQUE,
                    plan_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    UNIQUE (experiment_id, version)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_experiment_plan ON sessions(experiment_plan_id)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS experiment_idea_reviews (
                    review_id TEXT PRIMARY KEY,
                    idea_id TEXT NOT NULL,
                    snapshot_json TEXT NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_idea_reviews ON experiment_idea_reviews(idea_id)")

    def _connect(self):
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _plan_fields(row):
        fields = json.loads(row["plan_json"])
        # Versions saved before the role was stored used A as control.
        fields.setdefault("control_group", "A")
        fields.setdefault("idea_review_id", None)
        return fields

    def _plan(self, row):
        return {
            **self._plan_fields(row),
            "plan_id": row["plan_id"],
            "experiment_id": row["experiment_id"],
            "version": row["version"],
            "source_session_id": row["source_session_id"],
            "created_at": row["created_at"],
        }

    def get(self, plan_id):
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM confirmed_experiment_plans WHERE plan_id=?", (plan_id,)).fetchone()
            return self._plan(row) if row else None

    def create(self, plan: PlanConfirmation):
        fields = plan.model_dump(exclude={"parent_plan_id", "source_session_id", "request_id"})
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if plan.request_id:
                existing = conn.execute(
                    "SELECT * FROM confirmed_experiment_plans WHERE request_id=?", (plan.request_id,)
                ).fetchone()
                if existing:
                    if self._plan_fields(existing) != fields:
                        raise ValueError("本次确认请求已经关联另一份方案，请刷新后重试。")
                    return self._plan(existing)
            experiment_id = uuid4().hex
            version = 1
            source_session_id = plan.source_session_id
            if plan.parent_plan_id:
                parent = conn.execute(
                    "SELECT * FROM confirmed_experiment_plans WHERE plan_id=?",
                    (plan.parent_plan_id,),
                ).fetchone()
                if not parent:
                    raise LookupError("找不到要修订的方案。")
                if plan.control_group != self._plan_fields(parent)["control_group"]:
                    raise ValueError("修订方案需沿用原版本的对照组设置。")
                experiment_id = parent["experiment_id"]
                source_session_id = parent["source_session_id"]
                version = conn.execute(
                    "SELECT MAX(version) + 1 FROM confirmed_experiment_plans WHERE experiment_id=?",
                    (experiment_id,),
                ).fetchone()[0]

            plan_id = uuid4().hex
            conn.execute(
                "INSERT INTO confirmed_experiment_plans VALUES (?, ?, ?, ?, ?, ?, ?)",
                (plan_id, experiment_id, version, source_session_id, plan.request_id,
                 json.dumps(fields, ensure_ascii=False), int(time.time())),
            )
            return self._plan(conn.execute(
                "SELECT * FROM confirmed_experiment_plans WHERE plan_id=?", (plan_id,)
            ).fetchone())

    def list(self):
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                SELECT p.*, (SELECT s.session_id FROM sessions s WHERE s.experiment_plan_id=p.plan_id
                              ORDER BY s.created_at DESC, s.rowid DESC LIMIT 1) AS latest_session_id
                FROM confirmed_experiment_plans p ORDER BY p.created_at DESC, p.rowid DESC LIMIT 100
            """).fetchall()
            return [{**self._plan(row), "latest_session_id": row["latest_session_id"]} for row in rows]

    def recent_results(self, *, before=None, exclude_session_id=None):
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                WITH previous AS (
                    SELECT s.*, ROW_NUMBER() OVER (
                        PARTITION BY s.experiment_plan_id ORDER BY s.created_at DESC, s.rowid DESC
                    ) AS result_rank
                    FROM sessions s
                    WHERE s.experiment_plan_id IS NOT NULL AND
                          (? IS NULL OR s.created_at < ? OR (s.created_at = ? AND s.rowid <
                           (SELECT rowid FROM sessions WHERE session_id=?)))
                )
                SELECT p.*, s.session_id AS result_session_id, s.file AS result_file, s.stats_output
                FROM confirmed_experiment_plans p JOIN previous s ON s.experiment_plan_id=p.plan_id
                WHERE s.result_rank=1 ORDER BY s.created_at DESC LIMIT 50
            """, (before, before, before, exclude_session_id)).fetchall()
            return [{
                "plan": self._plan(row), "session_id": row["result_session_id"],
                "file": row["result_file"], "stats_output": row["stats_output"],
            } for row in rows]

    def save_idea_review(self, snapshot):
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO experiment_idea_reviews VALUES (?, ?, ?)",
                (snapshot["review_id"], snapshot["idea_id"], json.dumps(snapshot, ensure_ascii=False)),
            )

    def get_idea_review(self, review_id):
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT snapshot_json FROM experiment_idea_reviews WHERE review_id=?", (review_id,)
            ).fetchone()
        return json.loads(row["snapshot_json"]) if row else None

    def idea_discussion(self, idea_id):
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                SELECT snapshot_json FROM experiment_idea_reviews WHERE idea_id=?
                ORDER BY rowid DESC LIMIT 20
            """, (idea_id,)).fetchall()
        return [json.loads(row["snapshot_json"]) for row in reversed(rows)]

    def list_ideas(self):
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                SELECT snapshot_json FROM experiment_idea_reviews
                WHERE rowid IN (SELECT MAX(rowid) FROM experiment_idea_reviews GROUP BY idea_id)
                ORDER BY rowid DESC LIMIT 40
            """).fetchall()
        snapshots = (json.loads(row["snapshot_json"]) for row in rows)
        return [{key: snapshot[key] for key in ("idea_id", "idea", "created_at")} for snapshot in snapshots]
