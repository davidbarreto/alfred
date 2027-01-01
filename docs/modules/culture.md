# Culture (events advisor)

Concerts, orchestra, opera, musicals, theatre and cinema. Alfred keeps the user's taste and the events found; a skill does the searching and judging ([advisors.md](../advisors.md)). Built so far: **favourites**, the **settings**, the **Spotify import**, **events** (booking, attendance, reminders) and the **events budget**. Code: `features/culture/`.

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

## Events (`culture.events`, `culture.events_performers`, migration 120)

A show found or booked: `category`, `title`, `city_id` (required; default Home's city), `venue_name` / `venue_place_id`, `starts_on`, `start_time`, `ends_on` (runs and festivals), `on_sale_at`, `book_by`, `price_eur` with `price_seen_on`, `url` (http/https only), `source` (manual, scout), `reason`, `status` (new, interested, booked, dismissed), `dismissed_reason`, `show_grade`, `visit_id`, `activity_log_id`, performers (matched to a favourite by name).

- **Added once:** the same title (ignoring case and accents), city and first day returns the existing event unchanged, dismissed ones included.
- **Derived, not stored** (`outcome` of a booked event): `upcoming`, `ask` (the day passed, not answered), `attended` (visit `visited`), `missed`.

### Booking

`book` needs a venue: `venue_place_id`, else a name (from the request or the event), found in the city or created as a place of kind `venue`. A run also needs the `date` booked. Alfred then:

1. Finds the one trip running that day in the city (if any).
2. Creates **one** calendar event titled after the show (all day when it has no time) and lists the calendar events it overlaps (`clashes`; those marked free are ignored). A calendar failure never stops the booking.
3. Creates a `planned` travel visit carrying that calendar event, so the visit never makes a second one. Ticket charges link to the visit (`travel_visit link`).

- **The trip is usually registered after the ticket:** update that visit's trip (`travel_visit update --trip`), never add a second visit.
- A booked visit with no trip is **not** on the wishlist: `VisitRepository` leaves it out of the `no_trip` list and of the trip ideas.
- The trip page shows the show's title on its visit.
- Updating a booked single-date show's day, time or venue moves the visit (and through it the calendar event; an all-day one is left alone). A run keeps the performance booked.
- `dismiss` on a booked show cancels it: the visit and calendar event are deleted (linked charges stay as transactions). Deleting an event does the same, except an attended show keeps its visit.
- **Timezone:** times are the venue's wall time. The zone is `timezone` from the request, else the trip stay's, else the user's: **pass it when booking abroad before the trip has its stay**.

### Did you go?

`attend` (from the show's day on) marks the visit `visited` with the optional venue grade, stores `show_grade` and logs the category's activity (`culture.category_activities`) at the show's time, once (`activity_log_id`); it also marks the day plan's block. `miss` marks the visit `missed`. A visit marked visited from travel gets its activity logged by the reminder run (up to 30 days later). The visit grade rates the venue and feeds the place's average; `show_grade` rates the show.

### Reminders

Part of the hourly reminder digest (`culture/reminders.py`), for `new` and `interested` events: tickets on sale soon (once, `on_sale_reminder_days` before) and on sale today; book by (once, `book_by_reminder_days` before). For booked ones past their day: "Did you go?" every 3 days for 14 days. Links use `PORTAL_URL`.

### Budget

`GET /culture/budget?year=`: `budget_eur` is the monthly budgets of the `culture.budget_tag` finance tag summed over the year's twelve budget months (cycle start day); `spent_eur` every expense carrying the tag, **including** charges that finance's tag budgets count under an older tag (a ticket also tagged `travel` counts once here); `committed_eur` the price of booked shows of the year with no charge linked to their visit; `left_eur` = budget − spent − committed (null without a budget). `include_travel=true` adds the year's travel money for away shows. A ticket charge counts as spent only once it carries the tag.

## Settings (`culture.*`, `/settings#culture`)

Usual countries, short-trip cities, family-visit cities, companions, ticket price limit, budget finance tag, activity per category (`concert: Concerts`, one per line), reminder days before on-sale and book-by, and the import switch. The budget tag, activities, reminder days and import switch act on their own; usual countries, cities, companions and ticket price limit are for the scout skill. Softer taste belongs in memory with `topic=culture`.

## Surfaces

| Where | What |
|---|---|
| API | `/culture/favourites` (filters kind, rating, state, category, family, source, q), `/culture/favourites/{id}` (get, patch, delete = remove), `/culture/settings`, `/culture/import/spotify`, `/integration/spotify` (`status`, `oauth/url`, `oauth/callback`, `DELETE`) |
| Commands / MCP | `favourite` (list, add, rate, confirm, remove), MCP `alfred_favourite`. Rating a suggestion confirms it. Not in the Telegram menu. Intents `favourite.add`, `favourite.list` |
| Portal | `/culture/favourites` (suggestions, add, filters, Spotify card), `/culture/favourites/suggestions` |
| API (shows) | `/culture/events` (filters status, category, city, city_id, date_from, date_to, outcome, past, on_sale_soon), `/culture/events/{id}` (get, patch, delete), `.../interested`, `.../dismiss`, `.../book`, `.../attend`, `.../miss`, `/culture/budget` |
| Commands / MCP (shows) | `show` (list, get, add, update, interested, dismiss, book, attend, miss, budget), MCP `alfred_show` (`event` is the calendar). Not in the Telegram menu. Intents `show.list`, `show.budget` |
| Portal (shows) | `/culture` (money, did you go, booked, on sale soon, interested, new; 5 each), `/culture/shows?view=` (full lists and history), `/culture/events/{id}` (detail, booking, grades) |
