"""An item's score: an uploaded file under MEDIA_STORAGE_DIR (`study/scores/<item_id>.<ext>`), else the ```alphatex
block of its material, else its ```theory block rendered by the theory generator."""
import logging
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.music.theory.blocks import first_block
from app.features.music.theory.generator import render
from app.features.study.items.repository import StudyItemRepository
from app.features.study.plans.schemas import StudyPlanItemRead
from app.features.study.scores.formats import ALPHATEX, FORMATS, ScoreFormat, check_score
from app.shared.protocols.audio import FileStorage

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ScoreContent:
    format: ScoreFormat
    data: bytes


def score_path(item_id: int, ext: str) -> str:
    return f"study/scores/{item_id}.{ext}"


async def delete_score_files(storage: FileStorage | None, paths: list[str | None]) -> None:
    """After items are deleted (with their plan or unit), their score files go too."""
    if storage is None:
        return
    for path in paths:
        if path:
            await storage.delete(path)


class StudyScoreService:

    def __init__(self, session: AsyncSession, storage: FileStorage) -> None:
        self._items = StudyItemRepository(session)
        self._storage = storage

    async def set_score(self, item_id: int, filename: str | None, data: bytes) -> StudyPlanItemRead | None:
        item = await self._items.get_item(item_id)
        if item is None:
            return None
        ext = check_score(filename, data)
        path = score_path(item_id, ext)
        await self._storage.save(data, path)
        old = item.score_file
        item = await self._items.update_item(item, {"score_file": path})
        if old and old != path:
            await self._storage.delete(old)
        logger.info("Study item score set: id=%d format=%s bytes=%d", item_id, ext, len(data))
        return StudyPlanItemRead.model_validate(item)

    async def remove_score(self, item_id: int) -> StudyPlanItemRead | None:
        item = await self._items.get_item(item_id)
        if item is None:
            return None
        old = item.score_file
        if old:
            item = await self._items.update_item(item, {"score_file": None})
            await self._storage.delete(old)
            logger.info("Study item score removed: id=%d", item_id)
        return StudyPlanItemRead.model_validate(item)

    async def read_score(self, item_id: int) -> ScoreContent | None:
        """The score to show, first match wins; None when the item is unknown or has none.

        A theory block that no longer renders (written before validation) counts as no score.
        """
        item = await self._items.get_item(item_id)
        if item is None:
            return None
        if item.score_file:
            data = await self._storage.read(item.score_file)
            if data is not None:
                return ScoreContent(FORMATS[item.score_file.rsplit(".", 1)[-1]], data)
            logger.warning("Study item score file missing: id=%d path=%s", item_id, item.score_file)
        if (tex := first_block(item.material, "alphatex")) is not None:
            return ScoreContent(ALPHATEX, tex.encode())
        if (spec := first_block(item.material, "theory")) is not None:
            try:
                return ScoreContent(ALPHATEX, render(spec).alphatex.encode())
            except ValueError:
                logger.warning("Study item theory block does not render: id=%d", item_id)
        return None
