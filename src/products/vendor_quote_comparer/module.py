"""Connects the comparer's parts and hands them to the service."""

from __future__ import annotations

from uuid import UUID

from foundation.infrastructure.jobs import Job
from foundation.services import ProductModule, Services

from .api.routes import build_router
from .application.comparisons import READ_JOB, Comparisons
from .application.reading import PRODUCT, Reading
from .infrastructure.store import PostgresQuoteUnits


def create(services: Services) -> ProductModule:
    units = PostgresQuoteUnits(services.database)
    reading = Reading(units, services.model)

    async def read(job: Job) -> None:
        await reading.read(_org(job), UUID(job.payload["quote_id"]), job.payload["run"])

    async def give_up(job: Job) -> None:
        await reading.give_up(_org(job), UUID(job.payload["quote_id"]), job.payload["run"])

    return ProductModule(
        slug=PRODUCT,
        name="Vendor quote comparer",
        summary="Put vendor quotes on the same basis and see what to ask before you sign.",
        router=build_router(Comparisons(units)),
        jobs={READ_JOB: read},
        failed_jobs={READ_JOB: give_up},
    )


def _org(job: Job) -> UUID:
    if job.org_id is None:
        raise ValueError(f"{job.kind} needs an organization")
    return job.org_id
