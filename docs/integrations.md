# Integrations

External providers live under `backend/app/integrations/<provider>/` (layout in `CLAUDE.md`, Integration module layout). This file is the inventory and the quirks worth knowing before touching one.

## Inventory

| Provider | Role | Notes |
|---|---|---|
| **Notion** | Store for tasks and notes | Write-through cache: Alfred DB is the read layer, Notion the external store. `NotionStorageProvider` forwards every non-null record key to Notion. |
| **Google Calendar** | Store for calendar events | Write-through via `StorageProvider`; OAuth token in the `oauth_tokens` table; `sync()` pulls changes back in. |
| **Google Contacts** | Store for contacts | Write-through via `StorageProvider`; full CRUD scope (`contacts`); also one-way sync via `/integration/google-contacts/sync`. |
| **Google (Gemini)** | LLM provider | Chat, memory extraction, briefing formatting, session summaries, language pronunciation analysis (`gemini-2.5-flash` for audio). |
| **OpenAI** | LLM provider | Alternative `LlmProvider` implementation. |
| **sentence-transformers** | Embedding provider | Local; feeds `core.embeddings`. |
| **Spotify** | Favourites import (read only) | Top, followed and saved-track artists; optional `SPOTIFY_*` env. Rules and the policy risk: [modules/culture.md](modules/culture.md#spotify-import). |
| **Open-Meteo** | Weather | Morning briefing, dashboard, the `weather` command and metrics weather snapshots, at the weather place (`weather.*` setting: a location's coordinates, a city geocoded by name, else the Home location's coordinates; there is no built-in default); no API key required. |
| **Open-Meteo geocoding** | Where a city is | When a city is created (and in `scripts/backfill_city_covers.py`), its name, its country's name and ISO code go to the geocoding API (`OpenMeteoCityGeocoder`, `integrations/open_meteo/geocoder.py`); the match fills the city's coordinates and, when missing, the country's code. Each lookup is logged in `integration.provider_calls` (operation `geocode_city`: the city asked for, the match's coordinates and code). Keyless. |
| **Wikipedia / Wikimedia Commons** | City and country cover photos | `WikipediaClient` (`integrations/wikipedia/client.py`): the REST summary of "<City>, <Country>", then "<City>", names the article's lead image; the action API gives a 1600 px rendition and its author and licence (the credit shown on the page). The photo picker lists the article's images (`generator=images` on en.wikipedia, the same titles) or a Commons search (`generator=search`, file namespace, the words the user types), as 400 px thumbnails, keeping JPEG/PNG/WebP at least 1200 px wide and dropping names with flag, map, locator, coat, logo or seal; one call per picker open or search, and a 429 is shown as "Wikimedia is busy, try again in a minute" (503). Every call is logged in `integration.provider_calls` (operations `find_cover`, `cover_candidates`, `fetch_cover`: the titles or search words, and the file, size and credit found; never image bytes). Pasted image addresses are not logged. Only the city and country names are sent, with a generic User-Agent (`AlfredCityCovers/1.0`, no personal data). The image is downloaded once (`HttpImageFetcher`, `integrations/http/images.py`: public hosts only, the link-preview guard on every redirect hop, 5 MB cap, JPEG/PNG/WebP/GIF by their bytes) and stored under `MEDIA_DATA_DIR`; the same fetcher takes an image address the user pastes. Keyless. Off with `DISABLE_INTEGRATIONS`. |
| **OpenStreetMap tiles** | Places map basemap | Nothing is called from the server: the browser loads `tile.openstreetmap.org` tiles for the area being viewed (so OSM sees the viewer's IP and that area), with the attribution on the map. Leaflet itself comes from cdnjs. No key. |
| **Google Photos** | Photo links | Nothing is called: city and country pages link to `https://photos.google.com/search/<name>` (the user's own library searched by place) and trips to their album URL. |
| **Telegram** | Input channel | Reaches Alfred only via n8n; FastAPI has no Telegram client. Command menu limits: [assistant-layer.md](assistant-layer.md#telegram-command-menu). |
| **Codeforces / LeetCode** | Programming-practice sync | Feeds the `cs` schema. |

Supporting modules: `oauth_tokens/` (generic OAuth refresh-token store), `llm_calls/` (every LLM call is logged), `provider_calls/` (integration sync log), `http/` (shared pagination helpers).

## Quirks

- **Alfred-only fields never go to the provider.** `TaskService` strips `_ALFRED_ONLY_FIELDS` before every Notion call and skips the call entirely when an update touches only those fields. `CalendarEventService` does the same for Google, and `sync()` never writes them. Event `tags` are Alfred-only too, so a tags-only update works without OAuth. Full list: [modules/planning.md](modules/planning.md#alfred-only-fields).
- **Skipping an occurrence is Alfred-only; moving or ending one is written through to Google.** See [modules/planning.md](modules/planning.md#skipping-moving-and-ending-recurring-events). The instance-id format and the exception write are untested against real Google.
- **An expired Google link deletes its token.** When Google rejects the refresh token, the `GoogleTokenExpiredError` handler in `app/main.py` deletes it and returns 401, so `/integration/google-{calendar,contacts}/status` turns `authorized: false`. The portal's Calendar and Contacts pages then show a warning with a "Sign in to Google" link built from `/oauth/url` (`web/app/shared/google_auth.py`). The status also flips when the daily check below finds the token rejected.
- **`/status` confirms the link with Google once a day.** `GoogleAuthService` asks for a fresh access token on the first status call in 24 hours (the `/calendar` and `/contacts` pages make that call on load), and deletes the token if Google rejects it. Nothing checks on a schedule, and an unreachable Google leaves the token alone.
- **Google modified instances** (`recurringEventId` + `originalStartTime`) become overrides of their series during `sync()`, not standalone events.
- **Weather is best-effort.** `ConditionsProvider.get_current_conditions` has a 4 s timeout and must never block the caller.
- **Domain conflicts become 409** through one handler in `app/main.py` (shopping errors, for example), so they are warnings, not errors, in Telegram/MCP logs.
