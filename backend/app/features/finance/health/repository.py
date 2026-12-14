from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.health.tables import HealthSnapshot


class HealthSnapshotRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, **fields) -> HealthSnapshot:
        snapshot = HealthSnapshot(**fields)
        self._session.add(snapshot)
        await self._session.commit()
        await self._session.refresh(snapshot)
        return snapshot

    async def list(self, limit: int) -> list[HealthSnapshot]:
        result = await self._session.execute(select(HealthSnapshot).order_by(HealthSnapshot.id.desc()).limit(limit))
        return list(result.scalars().all())
