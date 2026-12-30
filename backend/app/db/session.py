from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from app.config import get_settings

database_url = get_settings().database_url
if database_url.startswith("postgresql://"):
    database_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

# Postgres JIT is off: the planner overrates the spend queries' cost and then spends about a second
# compiling each one, many times what running it takes. Alfred's queries are too small to gain from it.
engine = create_async_engine(
    database_url, future=True, echo=False, connect_args={"server_settings": {"jit": "off"}}
)
async_session = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        yield session
