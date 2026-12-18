"""The `ai` schema (workflow checkpoints) and the customer-free read views for the AI service.

Everything here runs under the schema-owner role, from a migration. The AI service's own role
(`settings.AI_DB_ROLE`) is created by infrastructure; it gets SELECT on the views and DML on the
checkpoint tables, and nothing at all on the business tables.
"""

from typing import Any

CHECKPOINT_SCHEMA = "ai"
VIEW_SCHEMA = "ai_read"

# The checkpoint tables, as langgraph-checkpoint-postgres (pinned in uv.lock) creates them. The
# runtime role cannot create tables, so the library's own setup() is never run there; a test in
# ai_service compares this schema with what the library expects.
CHECKPOINT_STATEMENTS = (
    "CREATE TABLE IF NOT EXISTS checkpoint_migrations (v INTEGER PRIMARY KEY)",
    """CREATE TABLE IF NOT EXISTS checkpoints (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        checkpoint_id TEXT NOT NULL,
        parent_checkpoint_id TEXT,
        type TEXT,
        checkpoint JSONB NOT NULL,
        metadata JSONB NOT NULL DEFAULT '{}',
        PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id))""",
    """CREATE TABLE IF NOT EXISTS checkpoint_blobs (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL,
        version TEXT NOT NULL,
        type TEXT NOT NULL,
        blob BYTEA,
        PRIMARY KEY (thread_id, checkpoint_ns, channel, version))""",
    """CREATE TABLE IF NOT EXISTS checkpoint_writes (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        checkpoint_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        idx INTEGER NOT NULL,
        channel TEXT NOT NULL,
        type TEXT,
        blob BYTEA NOT NULL,
        task_path TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx))""",
    "CREATE INDEX IF NOT EXISTS checkpoints_thread_id_idx ON checkpoints(thread_id)",
    "CREATE INDEX IF NOT EXISTS checkpoint_blobs_thread_id_idx ON checkpoint_blobs(thread_id)",
    "CREATE INDEX IF NOT EXISTS checkpoint_writes_thread_id_idx ON checkpoint_writes(thread_id)",
    # Marks every library migration (0..9) as applied so setup() has nothing left to do.
    "INSERT INTO checkpoint_migrations (v) SELECT g FROM generate_series(0, 9) g "
    "ON CONFLICT DO NOTHING",
)

# Retrieval index for the drafting agent (Story 9.4): one row per clause of a policy upload. The
# vector is a plain float array and similarity is computed by the service, so no extension is
# needed. Clause text is not stored here; only ids and numbers.
EMBEDDING_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS clause_embedding (
        upload_id BIGINT NOT NULL,
        clause_id BIGINT NOT NULL,
        run_id TEXT NOT NULL,
        model TEXT NOT NULL,
        embedding DOUBLE PRECISION[] NOT NULL,
        PRIMARY KEY (upload_id, clause_id))""",
)
EMBEDDING_TABLES = ("clause_embedding",)

# Purpose-built views. They list columns explicitly and never touch the customers table or any
# user, contact, photo or note column. Deleted claims, inspections and superseded answers are
# filtered out, so the service sees only live state.
VIEW_STATEMENTS = (
    f"""CREATE OR REPLACE VIEW {VIEW_SCHEMA}.claim AS
        SELECT id, claim_id, status, brand_id, battery_type_id, serial_number,
               purchase_date, as_of_date, policy_version_id
        FROM public.claims_claim WHERE deleted_at IS NULL""",
    f"""CREATE OR REPLACE VIEW {VIEW_SCHEMA}.inspection AS
        SELECT i.id, i.claim_id, i.number, i.mode, i.answer_seq
        FROM public.claims_inspection i
        JOIN public.claims_claim c ON c.id = i.claim_id
        WHERE i.deleted_at IS NULL AND c.deleted_at IS NULL""",
    f"""CREATE OR REPLACE VIEW {VIEW_SCHEMA}.pinned_rule_set AS
        SELECT c.id AS claim_pk, v.id AS policy_version_id, v.rule_set
        FROM public.claims_claim c
        JOIN public.policies_policyversion v ON v.id = c.policy_version_id
        WHERE c.deleted_at IS NULL""",
    f"""CREATE OR REPLACE VIEW {VIEW_SCHEMA}.current_answer AS
        SELECT a.id, a.inspection_id, a.question_id, a.fact_id, a.value, a.seq
        FROM public.claims_answer a
        JOIN public.claims_inspection i ON i.id = a.inspection_id
        JOIN public.claims_claim c ON c.id = i.claim_id
        WHERE a.superseded_at IS NULL AND i.deleted_at IS NULL AND c.deleted_at IS NULL""",
    # The engine's current result, by id and kind only: the service never sees an outcome or clause.
    f"""CREATE OR REPLACE VIEW {VIEW_SCHEMA}.evaluation AS
        SELECT e.id, e.inspection_id, e.answer_seq, e.kind
        FROM public.claims_evaluation e
        JOIN public.claims_inspection i ON i.id = e.inspection_id
        JOIN public.claims_claim c ON c.id = i.claim_id
        WHERE e.superseded_at IS NULL AND i.deleted_at IS NULL AND c.deleted_at IS NULL""",
)

VIEW_NAMES = ("claim", "inspection", "pinned_rule_set", "current_answer", "evaluation")
CHECKPOINT_TABLES = (
    "checkpoint_migrations",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
)


def create_schemas(cursor: Any) -> None:
    cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {CHECKPOINT_SCHEMA}")
    cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {VIEW_SCHEMA}")
    cursor.execute(f"SET LOCAL search_path = {CHECKPOINT_SCHEMA}")
    for statement in (*CHECKPOINT_STATEMENTS, *EMBEDDING_STATEMENTS):
        cursor.execute(statement)
    cursor.execute("SET LOCAL search_path = public")
    for statement in VIEW_STATEMENTS:
        cursor.execute(statement)
    cursor.execute(f"REVOKE ALL ON SCHEMA {CHECKPOINT_SCHEMA}, {VIEW_SCHEMA} FROM PUBLIC")


def grant_ai_role(cursor: Any, role: str) -> bool:
    """Give the AI role its rights; a no-op (False) if infrastructure has not created it yet."""
    cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
    if cursor.fetchone() is None:
        return False
    quoted = '"' + role.replace('"', '""') + '"'
    cursor.execute(f"GRANT USAGE ON SCHEMA {VIEW_SCHEMA} TO {quoted}")
    for view in VIEW_NAMES:
        cursor.execute(f"GRANT SELECT ON {VIEW_SCHEMA}.{view} TO {quoted}")
    cursor.execute(f"GRANT USAGE ON SCHEMA {CHECKPOINT_SCHEMA} TO {quoted}")
    for table in CHECKPOINT_TABLES:
        privileges = (
            "SELECT" if table == "checkpoint_migrations" else "SELECT, INSERT, UPDATE, DELETE"
        )
        cursor.execute(f"GRANT {privileges} ON {CHECKPOINT_SCHEMA}.{table} TO {quoted}")
    for table in EMBEDDING_TABLES:
        cursor.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON {CHECKPOINT_SCHEMA}.{table} TO {quoted}"
        )
    return True
