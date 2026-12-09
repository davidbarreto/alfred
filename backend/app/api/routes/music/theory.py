from fastapi import APIRouter, Depends, HTTPException, status

from app.api.auth import require_auth
from app.features.music.theory.generator import render
from app.features.music.theory.notes import TheorySpecError
from app.features.music.theory.schemas import TheoryRenderRead, TheoryRenderRequest

router = APIRouter(prefix="/music/theory", tags=["music"], dependencies=[Depends(require_auth)])


@router.post("/render", response_model=TheoryRenderRead)
async def render_spec(data: TheoryRenderRequest):
    """A theory spec (scale, arpeggio, arpeggio-progression, chromatic) to alphaTex; 422 with the reason."""
    try:
        rendered = render(data.spec)
    except TheorySpecError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return TheoryRenderRead(
        alphatex=rendered.alphatex, bars=rendered.bars, notes=len(rendered.notes), text_tab=rendered.text_tab
    )
