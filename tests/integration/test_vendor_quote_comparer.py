import asyncio
from typing import Any

import httpx
import pytest

from foundation.domain.errors import Unavailable
from foundation.infrastructure.jobs import MAX_ATTEMPTS
from tests.conftest import World
from tests.unit.test_vendor_quote_comparer import EMAIL, GLOVES, NEEDS, QUOTES

pytestmark = [pytest.mark.anyio, pytest.mark.integration]
BASE = "/api/v1/vendor-quote-comparer/comparisons"
BODY = {"name": "Q2", "currency": "USD", "needs": [n.model_dump(mode="json") for n in NEEDS]}
RATE = {"EUR": {"rate": "1.1", "as_of": "2026-12-20"}}


async def ready(world: World, email: str = "sam@example.com") -> tuple[httpx.AsyncClient, str]:
    client = await world.sign_up(email, email)
    response = await client.post(BASE, json=BODY)
    assert response.status_code == 201, response.text
    return client, f"{BASE}/{response.json()['id']}"


async def add(world: World, client: httpx.AsyncClient, url: str, vendor: str, text: str, ai: bool = False) -> Any:
    response = await client.post(f"{url}/quotes", json={"vendor": vendor, "text": text, "use_ai": ai})
    assert response.status_code == 202, response.text
    await world.work()
    return (await client.get(url)).json()


async def test_from_quotes_to_a_ranking(world: World) -> None:
    client, url = await ready(world)
    for vendor, text in QUOTES.items():
        view = await add(world, client, url, vendor, text)
    assert [r["vendor"] for r in view["not_ranked"]] == ["Euroclean"]  # No rate is assumed.
    settings = view["settings"] | {"rates": RATE, "version": view["version"]}
    view = (await client.put(f"{url}/settings", json=settings)).json()
    assert [r["rank"] for r in view["ranked"]] == [1, 2, 3] and view["settings_by"] == "sam@example.com"
    assert (view["ranked"][0]["vendor"], view["ranked"][0]["total"]) == ("Northgate", "797.12")
    export = await client.get(f"{url}/export.csv")
    assert export.headers["content-type"].startswith("text/csv") and "Northgate,1,87.5" in export.text
    quote = view["quotes"][0]
    assert (await client.get(f"{url}/quotes/{quote['id']}")).json()["text"] == QUOTES[quote["vendor"]]
    assert (await client.delete(f"{url}/quotes/{quote['id']}")).status_code == 204
    assert (await client.get(BASE)).json()[0]["quotes"] == 2
    assert (await client.delete(url)).status_code == 204
    assert (await client.get(url)).status_code == 404


async def test_the_ai_reads_free_text_and_its_mistakes_are_listed(world: World) -> None:
    client, url = await ready(world)
    invented = GLOVES.model_copy(update={"price": 7})
    world.model.answers = [{"items": [GLOVES.model_dump(), invented.model_dump()], "terms": []}]
    view = await add(world, client, url, "Glover", EMAIL, ai=True)
    row = view["not_ranked"][0]
    assert row["method"] == "ai" and row["lines"][0]["packs"] == 50 and "price 7" in row["rejected"][0]


async def test_without_ai_the_rules_read_the_quote_and_say_why(world: World) -> None:
    client, url = await ready(world)
    view = await add(world, client, url, "Northgate", QUOTES["Northgate"], ai=True)
    assert "not switched on" in view["quotes"][0]["error"] and view["ranked"][0]["method"] == "rules"
    world.model.answers = [Unavailable("The AI service is busy.")]
    view = await add(world, client, url, "Other", QUOTES["Northgate"], ai=True)
    assert view["quotes"][1]["error"] == "The AI service is busy."


async def test_an_older_job_cannot_overwrite_a_newer_text(world: World) -> None:
    client, url = await ready(world)
    created = (await client.post(f"{url}/quotes", json={"vendor": "V", "text": "Old, box of 10, $1.00"})).json()
    quote = f"{url}/quotes/{created['quotes'][0]['id']}"
    change = {"text": "Nitrile gloves, box of 100 each, $9.00", "run": 1}
    answers = await asyncio.gather(*(client.put(quote, json=change) for _ in range(4)))
    assert sorted(r.status_code for r in answers) == [202, 409, 409, 409]
    await world.work()
    view = (await client.get(url)).json()
    assert view["quotes"][0]["run"] == 2 and view["not_ranked"][0]["lines"][0]["pack_price"] == "9.0000"


async def test_two_people_cannot_overwrite_settings(world: World) -> None:
    client, url = await ready(world)
    settings = (await client.get(url)).json()["settings"] | {"version": 1}
    answers = await asyncio.gather(*(client.put(f"{url}/settings", json=settings) for _ in range(4)))
    assert sorted(r.status_code for r in answers) == [200, 409, 409, 409]


async def test_settings_are_checked(world: World) -> None:
    client, url = await ready(world)
    settings = (await client.get(url)).json()["settings"] | {"version": 1}
    for wrong in (
        {"rates": {"EUR": {"rate": "1.1"}}}, {"rates": {"EUR": {"rate": "1.1", "as_of": "2999-01-01"}}},
        {"rates": {"USD": {"rate": "1", "as_of": "2026-12-20"}}},
        {"rates": {"EUR": {"rate": 0, "as_of": "2026-12-20"}}},
        {"weights": {"cost": 0, "lead_time": 0, "warranty": 0, "payment": 0}},
    ):
        assert (await client.put(f"{url}/settings", json=settings | wrong)).status_code == 422, wrong


async def test_inputs_are_checked(world: World) -> None:
    client, url = await ready(world)
    need = BODY["needs"][0]
    for wrong in (
        {"needs": []}, {"needs": [need | {"unit": "blob"}]}, {"needs": [need, need]}, {"name": " "}, {"name": "a\x00"},
        {"needs": [need | {"quantity": "1e30"}]}, {"currency": "XXX"},
        {"needs": [need | {"name": f"item {i}"} for i in range(51)]},
    ):
        assert (await client.post(BASE, json=BODY | wrong)).status_code == 422, wrong
    await add(world, client, url, "Acme", "x")
    assert (await client.post(f"{url}/quotes", json={"vendor": "ACME ", "text": "x"})).status_code == 409
    assert (await client.post(f"{url}/quotes", json={"vendor": "B", "text": "x" * 50_001})).status_code == 422


async def test_limits_hold_when_requests_arrive_together(world: World) -> None:
    client, url = await ready(world)
    async with world.services.database.transaction() as db:
        org = (await (await db.execute("SELECT id FROM organizations")).fetchone())["id"]
    async with world.services.database.transaction(org) as db:
        await db.execute(
            """INSERT INTO vendor_quote_comparisons (org_id, name, currency, needs, settings, created_by)
               SELECT %s, 'n', 'USD', '[]', '{}', 'x' FROM generate_series(1, 497)""",
            (org,),
        )
    bodies = [{"vendor": f"V{i}", "text": "x"} for i in range(6)]
    answers = await asyncio.gather(*(client.post(f"{url}/quotes", json=b) for b in bodies))
    assert sorted(r.status_code for r in answers) == [202, 202, 402, 402, 402, 402]
    assert (await client.post(BASE, json=BODY)).status_code == 402


async def test_a_comparison_holds_twenty_quotes_and_lists_are_paged(world: World) -> None:
    client, url = await ready(world)
    codes = [(await client.post(f"{url}/quotes", json={"vendor": f"V{i}", "text": "x"})).status_code for i in range(21)]
    assert codes == [202] * 20 + [422]
    await client.post(BASE, json=BODY | {"name": "Second"})
    first = (await client.get(f"{BASE}?limit=1")).json()
    rest = (await client.get(f"{BASE}?limit=1&before={first[0]['id']}")).json()
    assert [c["name"] for c in first + rest] == ["Second", "Q2"]


async def test_customers_cannot_reach_each_other(world: World) -> None:
    ann, url = await ready(world, "ann@example.com")
    bob, _ = await ready(world, "bob@example.com")
    view = await add(world, ann, url, "Northgate", QUOTES["Northgate"])
    quote = f"{url}/quotes/{view['quotes'][0]['id']}"
    attempts = [
        bob.get(url), bob.delete(url), bob.put(f"{url}/settings", json=view["settings"] | {"version": 1}),
        bob.get(f"{url}/export.csv"), bob.post(f"{url}/quotes", json={"vendor": "B", "text": "x"}), bob.get(quote),
        bob.put(quote, json={"text": "x", "run": 1}), bob.delete(quote),
    ]
    assert [r.status_code for r in await asyncio.gather(*attempts)] == [404] * len(attempts)
    assert len((await bob.get(BASE)).json()) == 1


async def test_the_database_itself_separates_customers(world: World) -> None:
    client, url = await ready(world)
    await add(world, client, url, "Northgate", QUOTES["Northgate"])
    async with world.services.database.transaction() as db:
        org = (await (await db.execute("SELECT id FROM organizations")).fetchone())["id"]
        for table in ("vendor_quote_comparisons", "vendor_quote_quotes"):
            assert (await (await db.execute(f"SELECT count(*) AS n FROM {table}")).fetchone())["n"] == 0
    async with world.services.database.transaction(org) as db:
        assert (await (await db.execute("SELECT count(*) AS n FROM vendor_quote_quotes")).fetchone())["n"] == 1


async def test_a_job_that_keeps_failing_marks_the_quote(world: World) -> None:
    client, url = await ready(world)
    world.model.answers = [RuntimeError("bug")] * MAX_ATTEMPTS
    await client.post(f"{url}/quotes", json={"vendor": "V", "text": "x", "use_ai": True})
    for _ in range(MAX_ATTEMPTS):
        assert await world.worker.run_one()
        async with world.services.database.transaction() as db:
            await db.execute("UPDATE jobs SET run_at = now() WHERE failed_at IS NULL")
    quote = (await client.get(url)).json()["quotes"][0]
    assert quote["status"] == "failed" and "app failed" in quote["error"]
