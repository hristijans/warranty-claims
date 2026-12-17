import json

import httpx
import pytest

from ai_service.agents import tools
from ai_service.agents.proposals import ProposalClient
from ai_service.agents.tools import ToolSpec


def test_every_tool_is_a_proposal_or_a_read() -> None:
    tools.check()
    assert {t.kind for t in tools.TOOLS} == {"propose", "read"}
    assert len({t.name for t in tools.TOOLS}) == len(tools.TOOLS)


@pytest.mark.parametrize(
    "bad",
    [
        ToolSpec("confirm_answer", "propose", "proposal.confirm"),
        ToolSpec("submit", "propose", "inspection.submit"),
        ToolSpec("decide", "propose", "decision.create"),
        ToolSpec("peek", "read", "customers_customer"),
        ToolSpec("sneaky", "read", "proposal.confirm"),
    ],
)
def test_the_build_fails_on_a_tool_that_could_confirm_submit_or_decide(bad: ToolSpec) -> None:
    with pytest.raises(ValueError):
        tools.check((*tools.TOOLS, bad))


@pytest.mark.anyio
async def test_the_client_only_posts_proposals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND_URL", "http://backend")
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"id": "1"}})

    client = ProposalClient(transport=httpx.MockTransport(handler))
    body = await client.propose_answer(
        inspection_id=7, fact_id="swollen", raw_value=False, expected_answer_seq=0, on_behalf_of="3"
    )
    assert body["ok"] is True
    request = seen[0]
    assert request.url.path == "/api/internal/inspections/7/proposals"
    assert request.headers["Authorization"] == "Bearer tok"
    assert request.headers["X-On-Behalf-Of"] == "3" and request.headers["Idempotency-Key"]
    assert json.loads(request.content)["raw_value"] is False
    assert not hasattr(client, "confirm_proposal")
    await client.aclose()
