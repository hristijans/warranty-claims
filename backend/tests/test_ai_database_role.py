"""The AI service's database role sees customer-free views and writes only its checkpoints."""

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from django.db import connection

from claims.models import Answer, Claim
from commands import ai_schema
from customers.models import Customer
from tests.test_answers import _answer, _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx

# transaction=True: the AI role connects separately, so rows must be committed.
pytestmark = pytest.mark.django_db(transaction=True)
# ruff: noqa: F811

ROLE = "ai_role_under_test"
PASSWORD = "ai-role-test-password"


@pytest.fixture
def ai_conn(settings: Any) -> Iterator[psycopg.Connection[Any]]:
    db = connection.settings_dict
    with connection.cursor() as cursor:
        cursor.execute(f"DROP ROLE IF EXISTS {ROLE}")
        cursor.execute(f"CREATE ROLE {ROLE} LOGIN PASSWORD '{PASSWORD}'")
        assert ai_schema.grant_ai_role(cursor, ROLE)
    conn = psycopg.connect(
        host=db["HOST"],
        port=db["PORT"],
        dbname=db["NAME"],
        user=ROLE,
        password=PASSWORD,
        autocommit=True,
    )
    try:
        yield conn
    finally:
        conn.close()
        with connection.cursor() as cursor:
            cursor.execute(f"DROP OWNED BY {ROLE}")
            cursor.execute(f"DROP ROLE {ROLE}")


def _fails(conn: psycopg.Connection[Any], sql: str) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(sql)


def test_role_reads_views_without_customer_data(
    ai_conn: psycopg.Connection[Any], ctx: Ctx, customer: Customer
) -> None:
    _tech, inspection = _setup(ctx, customer)
    _answer(_tech, inspection, "q1", False, 0)
    claim_row = ai_conn.execute("SELECT * FROM ai_read.claim").fetchall()
    assert len(claim_row) == 1
    columns = {d.name for d in ai_conn.execute("SELECT * FROM ai_read.claim").description or []}
    assert not columns & {"customer_id", "owner_id", "name", "phone", "email", "address"}
    assert ai_conn.execute("SELECT count(*) FROM ai_read.inspection").fetchone() == (1,)
    assert ai_conn.execute("SELECT count(*) FROM ai_read.pinned_rule_set").fetchone() == (1,)
    answers = ai_conn.execute("SELECT fact_id FROM ai_read.current_answer").fetchall()
    assert answers == [("swollen",)] and Answer.objects.count() == 1
    # no customer text appears in any column of any view
    needles = {customer.name, customer.phone, customer.email}
    for view in ai_schema.VIEW_NAMES:
        rows = ai_conn.execute(f"SELECT * FROM ai_read.{view}").fetchall()
        assert not any(str(cell) in needles for row in rows for cell in row if cell is not None)
    assert Claim.objects.count() == 1


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM public.customers_customer",
        "SELECT * FROM public.claims_claim",
        "SELECT * FROM public.claims_answer",
        "INSERT INTO public.claims_answer (id) VALUES (1)",
        "UPDATE public.claims_claim SET status = 'decided'",
        "DELETE FROM public.commands_auditentry",
        "INSERT INTO ai_read.claim (id) VALUES (1)",
        "UPDATE ai_read.claim SET status = 'decided'",
        "CREATE TABLE ai.sneaky (x int)",
        "CREATE TABLE public.sneaky (x int)",
        "DELETE FROM ai.checkpoint_migrations",
    ],
)
def test_role_cannot_touch_business_tables(ai_conn: psycopg.Connection[Any], sql: str) -> None:
    _fails(ai_conn, sql)


def test_role_owns_its_checkpoint_rows_only(ai_conn: psycopg.Connection[Any]) -> None:
    ai_conn.execute(
        "INSERT INTO ai.checkpoints (thread_id, checkpoint_id, checkpoint) VALUES ('t', 'c', '{}')"
    )
    ai_conn.execute("UPDATE ai.checkpoints SET metadata = '{}'")
    assert ai_conn.execute("SELECT count(*) FROM ai.checkpoints").fetchone() == (1,)
    ai_conn.execute("DELETE FROM ai.checkpoints")
    assert ai_conn.execute("SELECT max(v) FROM ai.checkpoint_migrations").fetchone() == (9,)


def test_granting_to_a_missing_role_is_a_no_op() -> None:
    with connection.cursor() as cursor:
        assert ai_schema.grant_ai_role(cursor, "no_such_role_anywhere") is False


def test_the_evaluation_view_exposes_no_outcome(
    ai_conn: psycopg.Connection[Any], ctx: Ctx, customer: Customer
) -> None:
    _setup(ctx, customer)
    cursor = ai_conn.execute("SELECT * FROM ai_read.evaluation")
    assert [d.name for d in cursor.description or []] == [
        "id",
        "inspection_id",
        "answer_seq",
        "kind",
    ]
    with pytest.raises(psycopg.errors.UndefinedColumn):
        ai_conn.execute("SELECT outcome FROM ai_read.evaluation")
    _fails(ai_conn, "SELECT outcome FROM public.claims_evaluation")


def test_role_writes_the_clause_index_and_nothing_else_new(
    ai_conn: psycopg.Connection[Any],
) -> None:
    ai_conn.execute("SET search_path = ai")
    ai_conn.execute(
        "INSERT INTO clause_embedding (upload_id, clause_id, run_id, model, embedding)"
        " VALUES (1, 2, 'r', 'm', %s)",
        ([0.5, 1.0],),
    )
    row = ai_conn.execute("SELECT embedding FROM clause_embedding WHERE upload_id = 1").fetchone()
    assert row is not None and row[0] == [0.5, 1.0]
    ai_conn.execute("DELETE FROM clause_embedding WHERE upload_id = 1")
    _fails(ai_conn, "SELECT 1 FROM public.policies_policyversion")
