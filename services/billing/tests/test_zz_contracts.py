"""Contract test (runs last): every event this service staged during the test run matches its schema."""
from sqlalchemy import select

from sh_common.contracts import contract_errors
from sh_common.models import OutboxMessage


async def test_every_published_event_matches_its_contract(state):
    async with state.db.sessionmaker() as s:
        rows = (await s.execute(select(OutboxMessage))).scalars().all()
    problems = {r.event_type: contract_errors(r.payload) for r in rows}
    assert not {k: v for k, v in problems.items() if v}, problems
