from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.goals.schemas import GoalCreate, GoalPlanSet, GoalUpdate
from app.features.finance.goals.tables import Goal, GoalPlan


class GoalRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, goal_id: int) -> Goal | None:
        result = await self._session.execute(select(Goal).where(Goal.id == goal_id))
        return result.scalars().first()

    async def list(self, status: str | None = None) -> list[Goal]:
        query = select(Goal).order_by(Goal.priority, Goal.id)
        if status is not None:
            query = query.where(Goal.status == status)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def create(self, data: GoalCreate) -> Goal:
        goal = Goal(**data.model_dump())
        self._session.add(goal)
        await self._session.commit()
        await self._session.refresh(goal)
        return goal

    async def update(self, goal_id: int, data: GoalUpdate) -> Goal | None:
        goal = await self.get(goal_id)
        if goal is None:
            return None
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(goal, field, value)
        await self._session.commit()
        await self._session.refresh(goal)
        return goal

    async def get_active_plan(self, goal_id: int) -> GoalPlan | None:
        result = await self._session.execute(
            select(GoalPlan).where(GoalPlan.goal_id == goal_id, GoalPlan.active.is_(True))
        )
        return result.scalars().first()

    async def list_plans(self, goal_id: int) -> list[GoalPlan]:
        result = await self._session.execute(
            select(GoalPlan).where(GoalPlan.goal_id == goal_id).order_by(GoalPlan.created_at.desc(), GoalPlan.id.desc())
        )
        return list(result.scalars().all())

    async def set_plan(self, goal_id: int, data: GoalPlanSet) -> GoalPlan:
        """Deactivate the goal's active plan and add the new one in one transaction."""
        await self._session.execute(
            update(GoalPlan).where(GoalPlan.goal_id == goal_id, GoalPlan.active.is_(True)).values(active=False)
        )
        plan = GoalPlan(goal_id=goal_id, **data.model_dump())
        self._session.add(plan)
        await self._session.commit()
        await self._session.refresh(plan)
        return plan
