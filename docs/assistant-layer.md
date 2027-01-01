# Assistant layer (commands, intents, MCP, Telegram menu)

Everything under `backend/app/assistant/`: a command registry shared by Telegram, the MCP server and the chat, plus natural-language intent detection. Read this before adding or changing a command.

## Commands

- Commands are declared in `COMMAND_DEFINITIONS` (`app/assistant/commands/registry.py`) and handled by per-domain handlers in `app/assistant/commands/handlers/`. A resolver parses the text and an executor runs the handler.
- Handlers build Pydantic models with `build_model()` so bad input is a 400, not a 500.
- Handlers that construct a `Filters` class directly must not rely on `Query(...)` defaults; see `CLAUDE.md` (Pydantic schema naming).
- Domain conflicts are wrapped in `HTTPException(409)` by the handler so Telegram/MCP logs a warning, not an error.

### Argument parsing

The resolver splits positional args on whitespace and gives the *last* `arg_key` the remainder, and MCP reserves the name `action`. So multi-field text cannot be positional. Examples:

- `/storyadd situation | task | action | result --strength 4 -t leadership,conflict` (single `text` arg, split on `|` in the handler)
- `/candidateadd How is on-call organised? --category Tech`

### `description` and `details`

Command definitions take an optional `details` field. It is not sent to Telegram; it is appended to the MCP tool description and is where enum values, units, formats and workflow belong. `description` stays one line; `details` only adds to it.

MCP params are strings, so structured input (for example `day_plan save`'s `days`) is a JSON string validated by the handler with a 400 message.

## Telegram command menu

Telegram's `setMyCommands` API has two limits that fail `POST /integration/telegram/set-commands` for *all* commands, not just the offending one:

- Each command `description` is capped at 256 characters (BadRequest 400 otherwise). Keep `description` at **200 characters or less** for headroom.
- The whole list is rejected with `BOT_COMMANDS_TOO_MUCH` when the combined command + description text exceeds ~5.7k characters, well before the documented 100-command cap (5679 accepted, 5825 rejected on 2026-10-23).

Only the daily-use commands listed in `_MENU_COMMANDS` (`app/api/routes/integrations/telegram.py`) are registered with Telegram. Add a command there to put it in the `/` menu; the rest still work when typed (for example `/catchup`, `/catchupapply`). `_fit_to_budget` truncates descriptions uniformly if the menu ever exceeds a 5000-character budget.

## Natural language (intents)

Typed text and Telegram voice go through intent detection (`app/assistant/intents/`):

1. A 1-NN embedding match against `intent_examples.py` picks the intent (for example `metric.start`).
2. Extraction schemas in `extraction_service.py` pull the arguments. Their field names must match the handler's argument keys. Fields the model leaves empty are dropped (`exclude_none`), so the handler's defaults apply.
3. The example set is re-seeded on deploy.

**Misrouted phrases are fixed by adding examples, not by changing resolver logic.** Sparse examples are the usual cause of misclassification.

### Name masking

A name in a phrase moves the embedding a lot, so a correct phrase with an unusual name can score under `intent_threshold`. When the first score misses, `detect_intent(text, session, threshold=...)` embeds the text again with every name Alfred knows replaced by a fixed placeholder per kind and keeps the best score (`get_top_intent_candidates` keeps each intent's best score over the text and its masked versions). The kinds, in priority order: `person` (contacts, "Casey"), `place` (active places, "Cafe Example") and `city` (every city, "Lisbon"); `PLACEHOLDER_BY_KIND` in `intent_examples.py`. Examples write a name as `{person}`, `{place}` or `{city}`; `IntentExample.embed_text` expands the marker and the seed embeds `embed_text`, so no real name reaches the index. Write **one** marked example per phrase shape and no named duplicates (a guard test rejects two examples with the same `embed_text`); a removed example's id is simply gone and the seed deletes the stale embedding.

- **Passes:** original; then the masked text, where a name that is two kinds (a contact and a shop both called "Carolina") counts as the more specific kind (person); then, only when some name is two kinds, the text with those names read as their next kind (place). It stops at the first score at or above the threshold, so a message that already matches never pays for more embeddings, and a name that is also a word ("Will") costs at most one extra embedding.
- **Lookup** (`intents/name_masking.py`): runs of up to three words, then single words, compared with `fold()` (case, accents, Cyrillic/Latin do not matter); the text keeps its `'s`. A close spelling (0.8 similarity, 4+ letters) counts only for contacts and only after a possessive or a lead word like "when is", "call", "with". Single-word places need 5+ letters and are skipped when named like a kind or a generic word ("Gym", "Office", "Market"); Home and work places are never masked; the words of a multi-word place or city are not names on their own. Single-word cities need 4+ letters.
- **Index** (`app/shared/utils/name_index.py`): built from contacts, active places and cities in three queries, cached 5 minutes, cleared (`invalidate_name_index()`) when a contact is synced, created, edited or deleted and when a place or city is created, edited or deleted. Other kinds (shopping products, routines, trip names) are not masked: add one by adding a kind to `KINDS`, a placeholder and a loader entry once the tester shows a need.

The masked text is used only for the embedding; the shortlist LLM, extraction and handlers get the original. Never log either text above DEBUG.

### Testing intent matching

`POST /commands/intent-test` (`text` or up to 50 `texts`, `limit` default 10, optional `expect` intent) scores a phrase against **every** example with no threshold, using the same provider and search as `detect_intent` (`score_all_examples`). Read-only: no LLM call, nothing executed, the text is never logged above DEBUG. Each result has the `outcome` (`command` at or above `intent_threshold`, `shortlist` between the floor and the threshold, else `no_command`), both thresholds, the top `limit` ranked `matches`, `by_intent` (best example of each intent with its rank in the full ranking, so a near miss shows) and, with `expect`, that intent's best score, rank and gap to the winner (an unknown `expect` is a 400 listing the valid intents). Code: `intents/intent_test_service.py`. Surfaces: the portal page `/insights/intents` (linked from Insights and from the Intent detection group in `/settings`; a GET form, one phrase per line) and the MCP command `assistant intent_test` (one phrase per call, `--limit`, `--expect`; not in the Telegram menu). Each result also has `original_top`, and `masked_text` / `masked_top` when a contact name was masked (the ranking shown is the masked one only when the original misses the threshold, as in detection). Workflow: test the phrase, add examples to `intent_examples.py`, redeploy, test again.

## Memory and focus

Which store to use, with examples: [modules/memory.md](modules/memory.md).

`memory` (`list`, `search`, `add`, `update`, `forget`; MCP `alfred_memory`) is how Claude and the advisor skills save facts about the user. `add` goes through `MemoryService.upsert`, so a near-duplicate is reinforced (the reply's `created` says which); `forget` sets `active=false` and never deletes. `list` and `search` show active memories unless `active=false`, filter by `topic`, and `search` takes `semantic=true`. The resolver leaves typed memory text as written (no date or priority extraction). Not in the Telegram menu: Telegram users just tell Alfred in chat. Handler: `handlers/memory.py`.

`focus` (`set`, `list`, `clear`; MCP `alfred_focus`) writes `focus:<name>` items to working memory, with a required end. It is the only way a client writes working memory. Not to be confused with `assistant focus` (`/focus`), which recommends what to do next. Handler: `handlers/focus.py`.

## Favourites

`favourite` (`list`, `add`, `rate`, `confirm`, `remove`; MCP `alfred_favourite`) is the user's taste for concerts, stage and cinema ([modules/culture.md](modules/culture.md)). `add` is an upsert by name and kind; `--source scout` only suggests. Not in the Telegram menu. Handler: `handlers/favourite.py`.

## Shows

`show` (`list`, `get`, `add`, `update`, `interested`, `dismiss`, `book`, `attend`, `miss`, `budget`; MCP `alfred_show`) is the concerts, stage and cinema found or booked ([modules/culture.md](modules/culture.md#events-cultureevents-cultureevents_performers-migration-120)); `event` stays the calendar. The resolver leaves titles as written (no date extraction). `--city`/`--country` resolve like `place`'s (`handlers/_city.py`). Not in the Telegram menu. Handler: `handlers/show.py`.

## Travel links

The financial advisor's `alfred_finance` commands (`cash_flow`, `emergency_fund`, `loan_*`, `goal_*`, `goal_plan_*`, `projection`, `upcoming`, `wishlist_affordability`, `health*`, and the read-only trend commands) live in `handlers/finance_planning.py`, `handlers/finance_health.py` and `handlers/finance_trends.py`; they are not in the Telegram menu, and the executor routes them straight from `execute` (they build their own services from the session). Writes are for the `alfred-financial-advisor` skill after the user agrees ([modules/finance-goals.md](modules/finance-goals.md)).

`travel_idea` (`list`, `get`, `add`, `update`, `shortlist`, `drop`, `book`, `delete`, `price`, `prices`; MCP `alfred_travel_idea`) stores trip ideas and the prices seen for them and computes the figures ([modules/travel.md](modules/travel.md#trip-ideas)); not in the Telegram menu. `travel_profile` (`get`, `set`, `pto`; MCP `alfred_travel_profile`) reads and writes the travel profile and computes the free windows and leave days ([modules/travel.md](modules/travel.md#travel-profile-and-free-time)); not in the Telegram menu. `travel_link` (`add`, `list`, `update`, `delete`, `suggest`) takes its owner as one of `--trip`, `--place`, `--city`, `--country`, `--idea` (an id) (id or name; an ambiguous city name is refused with its countries). `suggest` only reports where to look and what is saved; the web search is done by the MCP client, never by the backend. It is not in the Telegram menu (`_MENU_COMMANDS`). Restart the MCP container after a deploy that adds or changes commands.

## Places

`place` (`add`, `list`, `show`, `update`, `grade`, `archive`, `unarchive`, `delete`; MCP `alfred_place`) is the one command for every place, everyday or visited. Its handler (`handlers/place.py`) only composes location's `PlaceService`, organizer's everyday and travel-time services and travel's place and visit services (`PlaceServices` in `dependencies.py`). A place is named by id or name: everyday places first, then the places in `--city` (default the home city); a name in several cities is a 409 listing them. Visits, stays and links take a place the same way. `--city` defaults to the home city (a new city needs `--country`). `--everyday` defaults by kind (`EVERYDAY_KINDS` / `TRIP_KINDS` in `features/organizer/everyday_places/constants.py`) and is asked for the rest (restaurant, cafe, shop, park, venue, other: a 400 telling the client to ask). `--sells` (shopping category names) and `--from` travel minutes (`home:metro=20,foot=35;office:car=10`) are for everyday places only. `list --view everyday|visited|planned|all` (default everyday, with today's hours; visited = a visited visit or a begun stay, with grade and tags; planned = a planned visit or a future stay, nothing visited). `grade <place> <1-5> [--date] [--notes]` logs a visited visit with no trip. `show` returns the base place, its everyday view (sells, travel times) and its travel view (grade, tags, visits, stays, lifetime cost). Events link to a place with `event add/update --at <id or name>` (`place_id`; `--location` is the calendar's free text). Like `travel_link suggest`, the web search for opening hours is done by the MCP client and saved only after the user confirms; Alfred never searches. Not in the Telegram menu. Intents: `place.add`, `place.list`, `place.grade`. Details: [modules/places.md](modules/places.md).

## Contacts

`contact` (`list`, `search`, `get`, `birthday`, `birthdays`; MCP `alfred_contact`) answers with the name, phone and next birthday. `/commands/respond` formats these with a fixed template (`app/assistant/commands/contact_reply.py`), not the LLM, when every execution is a contact one: names and numbers are never rewritten, rows are not cut at 10 and phones are not sent to the model. Names are matched in `features/organizer/contacts/name_match.py`. In intent examples a person's name weighs heavily in the score, so add counter-examples that use the same names.

## Recall sources

`recall search` and the context added to chat replies share one search (`features/core/embeddings/user_context.py`): the `memory`, `note`, `note_title` (collapsed onto its note) and `task` sources plus the travel notes sources (`trip_note`, `leg_note`, `stay_note`, `visit_note`, `place_note`, `web_link_note`). Each keeps its own limit and threshold. A module that wants its free text found by both embeds it under its own source type and adds that type to `USER_CONTEXT_SOURCE_TYPES`.

## MCP

The MCP server (`mcp/`) builds one `alfred_*` tool per command group (`alfred_task`, `alfred_metric`, `alfred_day_plan`, ...) from the backend's command catalog. The catalog is fetched once at container startup, so a backend-only deploy does not refresh the tool schema Claude sees until the MCP container restarts. Calls send `X-Alfred-Client: mcp`.

The server also sends `instructions` on connect (`mcp/app/instructions.py`): where each kind of information goes, what to read first and when to write. Keep it short and in step with [modules/memory.md](modules/memory.md).
