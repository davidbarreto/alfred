# Culture (events advisor)

Concerts, orchestra, opera, musicals, theatre and cinema. Alfred keeps the user's taste and (later) the events found; a skill does the searching and judging ([advisors.md](../advisors.md)). Built so far: **favourites**, the **settings** and the **Spotify import**. Code: `features/culture/`.

## Favourites (`culture.favourites`, migration 119)

| Field | Meaning |
|---|---|
| `kind` | artist, band, work, composer, company, director, actor, venue, genre, song |
| `name`, `normalized_name` | the name as typed, and without case, accents or extra spaces; unique with `kind` |
| `categories` | concert, orchestra, opera, musical, theatre, cinema; empty = any |
| `rating` | love, like (default), avoid |
| `state` | suggested, confirmed, removed |
| `family` | children's or family taste, for family events only |
| `source` | manual, spotify, lastfm, export, scout |
| `external_id`, `score` | the provider's id and the import rules' ranking |

- **Removing** sets `state=removed` and keeps the row: no import or scout brings it back. The user adding it again does.
- **Adding** a name that exists (same kind) applies what the user said to it and confirms it; with `source=scout` an existing one is left alone and a new one is `suggested`.
- **Love, avoid and family** are only set by the user: the scout is refused (422) and the import never sets them.
- **Any edit by the user** turns an imported row into `source=manual`, so disconnecting Spotify does not delete it.

## Spotify import

Needs `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` and `SPOTIFY_REDIRECT_URI` (all optional; the app starts without them). Create an app at developer.spotify.com, register `https://<API_HOSTNAME>/integration/spotify/oauth/callback`, then use *Connect Spotify* on `/culture/favourites`.

- Scopes `user-top-read user-follow-read user-library-read`. The refresh token is in `integration.oauth_tokens` (provider `spotify`); a rotated one replaces it. A rejected one (`invalid_grant`) is deleted and the import answers `skipped: reconnect`.
- The OAuth `state` is signed with the API token and lasts 10 minutes; the callback has no other auth.
- Reads top artists (three time ranges), followed artists and saved tracks. Genres and popularity are not used. Only artists are imported.
- **Rules** (`imports/rules.py`): followed, or top in two ranges or more = confirmed *like*; only saved tracks or one range = *suggested*. Score: 10 if followed, 5 per range, 1 per saved track up to 4.
- An artist already listed (same Spotify id, else same name as an artist or band) is updated, not duplicated. Rating and family are never changed, a state only moves from suggested to confirmed, removed ones stay removed.
- **Disconnect** deletes the token and every favourite still `source=spotify`, and clears provider ids and scores from the rest.
- `POST /culture/import/spotify` runs it; the n8n workflow `AlfredCultureImport` does so on Mondays at 09:00 and sends a Telegram message only when Spotify has to be connected again. It answers 200 with `skipped` (disabled, not_configured, not_connected, reconnect) when it cannot run. The integration log keeps counts only.

**Policy risk, accepted by the user:** Spotify's developer policy does not allow building taste profiles from its content or feeding it to an AI model, so access may be revoked. Manual entry keeps working, and any other source can feed the same favourites.

## Settings (`culture.*`, `/settings#culture`)

Usual countries, short-trip cities, family-visit cities, companions, ticket price limit, budget finance tag, activity per category (`concert: Concerts`, one per line), reminder days before on-sale and book-by, and the import switch. Only the import switch has an effect so far; the rest are read by the events phase and the scout skill. Softer taste belongs in memory with `topic=culture`.

## Surfaces

| Where | What |
|---|---|
| API | `/culture/favourites` (filters kind, rating, state, category, family, source, q), `/culture/favourites/{id}` (get, patch, delete = remove), `/culture/settings`, `/culture/import/spotify`, `/integration/spotify` (`status`, `oauth/url`, `oauth/callback`, `DELETE`) |
| Commands / MCP | `favourite` (list, add, rate, confirm, remove), MCP `alfred_favourite`. Rating a suggestion confirms it. Not in the Telegram menu. Intents `favourite.add`, `favourite.list` |
| Portal | `/culture/favourites` (suggestions, add, filters, Spotify card), `/culture/favourites/suggestions` |
