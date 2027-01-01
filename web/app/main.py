import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware

import app.client as api
from app.config import get_settings
from app.routes import (
    auth, briefing, contacts, dashboard, overload, pause, tasks, tasks_insights, shopping, shopping_insights,
    calendar, notes, finance, finance_health, finance_planning, chat, insights, language, watcher, cs, study, interviews, interview_prep, metrics,
    activities, routines, plan, travel, culture, travel_ideas, place_geo, place_map, places, settings,
)

logging.basicConfig(level=logging.INFO)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await api.close()


app = FastAPI(title="Alfred Portal", docs_url=None, redoc_url=None, lifespan=lifespan)

_PUBLIC_PATHS = {"/login", "/logout"}


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path in _PUBLIC_PATHS or request.url.path.startswith("/static"):
            return await call_next(request)
        if not request.session.get("authenticated"):
            return RedirectResponse(f"/login?next={request.url.path}", status_code=302)
        return await call_next(request)


s = get_settings()
# add_middleware is LIFO: last added = outermost = runs first.
# SessionMiddleware must be outermost so request.session is ready for AuthMiddleware.
app.add_middleware(AuthMiddleware)
app.add_middleware(SessionMiddleware, secret_key=s.session_secret_key, https_only=False)

# Slim images may lack /etc/mime.types: the vendored alphaTab modules, worklet and fonts need real types.
for _type, _ext in (("text/javascript", ".mjs"), ("font/woff2", ".woff2"), ("font/woff", ".woff"), ("font/otf", ".otf")):
    mimetypes.add_type(_type, _ext)
_static = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(_static)), name="static")

app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(tasks_insights.router)
app.include_router(tasks.router)
app.include_router(shopping_insights.router)
app.include_router(shopping.router)
app.include_router(calendar.router)
app.include_router(contacts.router)
app.include_router(notes.router)
app.include_router(finance.router)
app.include_router(finance_health.router)
app.include_router(finance_planning.router)
app.include_router(insights.router)
app.include_router(briefing.router)
app.include_router(chat.router)
app.include_router(language.router)
app.include_router(watcher.router)
app.include_router(cs.router)
app.include_router(study.router)
app.include_router(metrics.router)
app.include_router(travel_ideas.router)  # before travel: /travel/ideas is not a trip id
app.include_router(travel.router)
app.include_router(culture.router)
app.include_router(activities.router)
app.include_router(routines.router)
app.include_router(place_geo.router)  # before places: /places/cities is not a place id
app.include_router(place_map.router)  # before places: /places/map is not a place id
app.include_router(places.router)
app.include_router(places.legacy_router)
app.include_router(settings.router)
app.include_router(plan.router)
app.include_router(interviews.router)
app.include_router(interview_prep.router)
app.include_router(pause.router)
app.include_router(overload.router)
