from pydantic import BaseModel, Field


class TheoryRenderRequest(BaseModel):
    spec: str = Field(min_length=1, description="The ```theory block's content: `key: value` lines")


class TheoryRenderRead(BaseModel):
    alphatex: str
    bars: int
    notes: int
    text_tab: str = Field(description="Plain six-line tab of the notes, to check frets without rendering")
