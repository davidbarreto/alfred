# Study (practice items, budget, daily session)

Study is the layer above every learning module: it turns plans into practice items, schedules them, keeps total learning time inside a weekly budget and reminds you. It is **backend rules only, no LLM**; an advisor skill (outside the backend) proposes plans and judges objectives through the commands below. Keep personal names (songs, teachers) out of code, fixtures and these docs.

## Data model (`study` schema)

All FKs inside the schema are `RESTRICT` except `plan_items.plan_id` (deleting a plan deletes its items and units, but a plan whose items have logs cannot be deleted: 409, abandon it instead). `done_at` is a `LocalDateTime`; "today" is `local_today()`.

| Table | Holds |
|---|---|
| `tracks` | A domain (Software Engineering seeded). `weekly_minutes` (its share; null = even split), `review_every_days` (7), `level_scale` (`cefr`/`grade`/`rating`), `paused_until` (inclusive local date) |
| `track_skills` | Level per skill area of a track (text, on the track's scale), `assessed_at`, one-line `note`. Set by the advisor |
| `plans` | One per gap or goal: `status` backlog / active / completed / abandoned, `priority`, tags |
| `plan_units` | Ordered steps of a path (concept, material, objective, `locked`/`current`/`done`, one `current` per plan). See "Paths" |
| `plan_items` | The practice items (below) |
| `practice_logs` | One row per session: `done_at`, `minutes`, `value`, `rating` 1-4, `source` (`telegram`/`portal`/`session`/`mcp`/`sync`/`grader`), `note` |
| `review_notes` | Append-only: what a review decided and why. The latest row per track gives "review due" |

## Items and scheduling

`features/study/scheduling/` holds pure functions (no I/O), tested without a database.

| Kind | Due | A log does | Done when |
|---|---|---|---|
| `one_shot` | until logged | records it | its first log |
| `drill` | on its cadence (`FREQ=DAILY`, `FREQ=WEEKLY;BYDAY=MO,WE,FR`, `FREQ=WEEKLY`; no `COUNT`/`UNTIL`) | moves `due_at` to the next cadence day after the log | the advisor marks the objective reached: it becomes `maintenance` |
| `maintenance` | FSRS (`shared/srs.py`, shared with language) | a rating (Again/Hard/Good/Easy, Good if omitted) pushes `due_at` out or brings it back | never; retire it |

- **Missed practice never escalates or counts as a miss.** A missed drill stays due; nothing piles up.
- The objective is text with an optional `target` + `comparator` + `target_unit`. **The backend never evaluates it**; the advisor does and calls `item_reached`.
- Done is derived (`StudyPlanItemRead.done`): a one-shot with a log, or a retired item. There is no `is_done` column.
- Skip hides an item until tomorrow (`snoozed_until`), no log and no penalty. Retiring is permanent.

## Paths

A plan with units is a **path**: an ordered sequence of units, each a concept, its exercises and one application, with an objective to pass. A path has **one goal**, and every unit is a step towards it; a second goal ("then arpeggios and improvising") is a second path, kept in the backlog. Items take a `unit_id` (a unit of the same plan, else 422) or none: a **path-wide** item (a warm-up, the piece the path builds towards) is active in every unit, and the advisor raises its target as units pass.

- **Unlocking:** activating a path (or creating one that fits) makes its first unit `current`. `unit_reached` on the current unit marks it `done`, makes the next `locked` unit by position `current`, and moves the done unit's unreached drills to maintenance (their `objective_reached_at` stays empty). One-shots stay as they are. After the last unit, the plan's `completion_suggested` is true.
- **Locked units are invisible to scheduling:** their items are never due, never in a session and cost 0 in the budget, so a long path fits its share. A path is priced at activation with the first unit as if current.
- **Writes:** units are inserted at a `position` (never before the current one; a unit added to an active path with nothing current starts at once), reordered (locked units only, always after the current and done ones), edited, and deleted (locked and never logged, else 409; its items go with it).
- **Completion suggestion** (`StudyPlanRead.completion_suggested`, active plans): a path with every unit done; a plain plan with nothing left open (no unlogged one-shot or drill still chasing its objective) and at least one item finished by practice.

## Theory generator (`features/music/theory/`)

Pure code, no tables, no LLM: a **spec** (`key: value` lines, or `;`-separated) becomes notes (string, fret) and then alphaTex, the notation alphaTab renders on the portal. An advisor writes only the spec, in a ```` ```theory ```` block of an item's `material`; it never writes notes. A block that does not render is refused on item create/update (422, "theory block N: ..."). Standard tuning only; alphaTex strings run 1 = high E.

| kind | Keys | Notes come from |
|---|---|---|
| `scale` | `key`, `scale` (major modes, natural/harmonic/melodic minor, pentatonic major/minor, blues), `system` | `3nps` (three notes per string from the first scale note at/above `position` on the lowest string; seven-note scales), `position` (a 4-fret box from `position`), `caged` (`shape` C/A/G/E/D: the key's root chord shape moved up, one fret below its barre to three above) |
| `arpeggio` | `key`, `chord` (maj, min, dim, aug, maj7, m7, 7, m7b5, dim7) | `strings: 3-1` = one chord tone per string from `position` (sweep shapes); otherwise a box like scales |
| `arpeggio-progression` | `chords` (Am7 D7 Gmaj7 Cmaj7), `beats_per_chord`, `position` | each chord's tones in the box around `position`, changing exactly on the chord change, starting on the tone nearest the last note and turning at the box edges; chord names are marked |
| `chromatic` | `pattern` (1234, 1324, ...), `position`, `strings` | finger n on fret position + n - 1, string by string |

Common keys: `sequence` (straight, 3rds, 4ths, groups-3, groups-4), `direction` (up, down, up-down), `subdivision` (quarters, 8ths, triplets, 16ths, sextuplets; 4/4 bars, the last one filled with rests), `tempo`, `title`, `strings` (default 6-1). A pitch reachable on two strings in a box is played on the lower one. `POST /music/theory/render` (spec → alphaTex, bars, notes, a plain-text tab; 422 with the reason) and the `theory` command preview a spec.

## Scores

An item's score, first match wins (`StudyPlanItemRead.score`: `file` / `alphatex` / `theory` / null): an **uploaded file** (`score_file`, migration 107: Guitar Pro `.gp/.gp3/.gp4/.gp5/.gpx`, MusicXML `.musicxml/.xml/.mxl`, or `.alphatex`; at most 5 MB, extension and magic bytes checked; stored under `MEDIA_STORAGE_DIR` as `study/scores/<item_id>.<ext>`), an ```` ```alphatex ```` block in its `material` (short licks, typed or pasted), or a ```` ```theory ```` block rendered by the generator. `PUT /study/items/{id}/score` (multipart `file`, replaces any earlier file), `DELETE` removes it, `GET` returns the score with `X-Score-Format: gp | musicxml | alphatex`. Deleting a plan or unit deletes its items' files. Songs from tab sites stay links.

## Weekly budget and the daily session

Settings (`/settings#study`, `study.*`): `weekly_minutes` 300, `daily_max_minutes` 45, `busy_day_hours` 9, `rest_days` none, `language_minutes_per_quota_unit` 1 (placeholder: language's share is not counted until the language tutor phase).

- **Cost of an item this week:** drill = minutes x cadence sessions; maintenance = minutes x sessions expected from its due date and interval (cheaper as items settle; it keeps counting until retired); one-shot = minutes once while open.
- **Shares:** each active track has its own `weekly_minutes`, else an even split of what explicit shares leave. Explicit shares above the budget are scaled down.
- **The share is a guide, never a limit.** A new plan goes live when its weekly cost fits its track's share, otherwise it waits in the backlog with `fit_note` ("Guitar: 40 min/week over its 150 min share"). Starting it (`activate`) always works and returns the same note; practice is never refused for the budget. `/study/insights` shows how often a track runs over.
- **History** (`GET /study/budget/history?weeks=12`, 1-52): per active track, the minutes logged in each Monday-based week (oldest first, this week last), its share today (past shares are not kept, so the line is today's) and `weeks_over` (weeks above the share).
- **Session** (`GET /study/today`, `StudyTodayService`): tracks by deficit (share minus minutes logged this Monday-based week), largest first, so a neglected track comes first and an over-practised one goes last. Within a track without a path: due drills, open one-shots, then the most overdue maintenance. A track with a current unit goes warm-up, current-unit exercises (role `exercise` or none), application (unit or path-wide), other due drills, open one-shots, then **at most one** maintenance item. Items that do not fit are skipped; the total never passes `daily_max_minutes`. Paused tracks are skipped.
- **Mode:** `none` on a rest day or during a global pause; `short` (one item, at most 10 minutes) when task overload is active or the day's busy time (merged timed events not marked free) is above `busy_day_hours`; otherwise `normal`. A short session still picks by deficit.
- **Idle tracks:** a track with open items and no minutes logged in 7 days is listed (`idle_tracks`) instead of nagging. "Review due" lists tracks whose last review note is older than `review_every_days`.

## Entry points

- **API** (`/music/theory/render`, `/study/*`): `plans` (create, overview, `PATCH` title/goal/priority/tags, transitions, `POST /{id}/items`, `GET|POST /{id}/units`, `POST /{id}/units/reorder`), `paths` (create a plan with units and path-wide items), `units/{id}` (patch, delete, `reached`), `items/{id}` (get, patch, `log`, `skip`, `objective-reached`, `retire`, `logs`, `score`), `today`, `budget` (+ `budget/history`), `logs` (recent, paginated, `track_id`/`since` filters; `logs/progress` per item since a date), `tracks` (create, patch, skills, reviews), `settings`. The log `source` comes from `X-Alfred-Client` (`web` portal, `n8n` telegram, anything else mcp).
- **Commands** (MCP `alfred_study`): `plans`, `today`, `budget`, `log`, `skip`, `item_add`, `item_update`, `item_reached`, `item_retire`, `plan_add`, `plan_update` (`--title`, `--goal`, `--priority`, `--tags`), `plan_action` (arg `verb`: activate, complete, abandon), `tracks`, `track_add`, `track_update`, `skill_set`, `review_add`, `reviews`, and for paths `path_add` (one JSON argument: track, title, goal, units with their items, path-wide items), `units`, `unit_add` (plan id + unit JSON), `unit_update`, `unit_reached`, `unit_reorder` (plan id + every locked unit id in order), `unit_delete`, `progress` (per item of a track since a date, default its last review: sessions, minutes, first → last value), `theory` (preview a spec); `item_add`/`item_update` take `--path-unit` (`none` = path-wide). An item is an id or a fragment of its description (an ambiguous fragment is a 409 listing the matches). Intents: `study.log`, `study.today`, `study.budget`, `study.skip`. Not in the Telegram menu. Restart the MCP container after a deploy that changes commands.
- **Reminder:** the hourly digest (`/core/reminders/due`) adds, once a day, "Practice today (~N min)" plus `study_items`. n8n sends one Telegram message per item with Done / Hard / Easy / Skip buttons (`study;<item id>;done|hard|easy|skip`, handled in `AlfredChat` through `POST /study/items/{id}/log` or `/skip`; Done = Good, Hard = Hard, Easy = Easy). Review-due and idle-track lines follow, each once a day. The route stays silent during a global pause.
- **Day plan:** a plan that starts today carries `study.session` (mode, reason, items with their minutes, review due); blocks point at items with kind `study_item` and the item id.
- **Portal** `/study`: a preview of today's session (Start practice, a Practise link per item to the session page), the weekly budget per track (the logged minutes link to `/study/log`; Edit sets a share or a pause), plans with their first 5 items (all on `/study/plans/{id}`), a log dialog, and add plan / add item forms. Backlog and past plans are listed below; every plan title links to its page, and a path shows its step count.
- **Insights** `/study/insights` (Insights on `/study`): a bar chart per active track, minutes per week for the last 12 weeks (amber above the share) against its share as a dashed line, and "over it in N of the last 12 weeks".
- **Plan page** `/study/plans/{id}`: a path reads as numbered **steps** (the portal's word for units) on a vertical line, "step N of M" in the head. Each step lists everything practised in it: the path-wide items (stored once, shown in every step with an "every step" chip) and its own, in session order (warm-up, exercises, application), plus its objective ("To pass") and concept ("Idea"). The current step is open with a Step passed button; passed and locked ones fold with their objective in the summary. Every item has a score dialog: the score rendered by alphaTab (vendored 1.9.0 under `web/app/static/vendor/alphatab/1.9.0/`, MPL-2.0; its "alphaTab.net" mark stays visible; shared helpers in `static/js/score-view.js`), an alphaTex editor with a live preview that saves into the item's ```` ```alphatex ```` block, and a file upload/remove. The "complete this plan?" nudge reads `completion_suggested`.
- **Session page** `/study/session` (linked from `/study` and, when `CORS_ORIGINS` is set (its first origin), from the Telegram practice line): a Today tab (the mixed session), a tab per active track (`?track=<id>`, from `GET /study/today?track_id=`: that track's due items in practice order sized to its daily slot, share ÷ 7, whatever the day's mode, plus the rest and the current unit's other items as "if you have more time"), and a plan mode (`?plan=<id>[&item=<id>]`, built in the portal from `GET /study/plans/{id}`: the plan's path-wide and current-unit items, every open item for a plan without units, plus the chosen item wherever it sits; retired and finished items left out). The chosen item (`item=`, or a `#session-item-<id>` link from `/study`) is scrolled to and its score opened. Practice links: the active plan card on `/study` and the plan page head (Practice), and a play icon on every non-retired item row.
- **Score player:** one score open at a time, driven from the **practice bar**, sticky at the bottom of `<main>` (the portal's scroll container, also alphaTab's `scrollElement` so the view follows playback): Play/Pause, tempo in BPM with ±1/±5 (the % of the score's tempo next to it; 25–200%), A/B loop points taken from the last tapped or played beat (`highlightPlaybackRange` + `applyPlaybackRangeFromHighlight`, so phones can loop without dragging; a drag still works on a computer and ticks Loop), Loop, Clear; under More: metronome, count-in, view (Tab / Notation / Both = alphaTab `staveProfile` Tab/Score/ScoreTab, remembered in `localStorage`), a track picker for multi-track files (the first stringed track is shown first, since a file's first track is often vocals or a melody) and "Only this track" (`changeTrackSolo`). **Cursor sync:** alphaTab moves the cursor as samples reach the audio system, not as they are heard, so on phones and Bluetooth headphones it runs ahead of the sound; the output's `samplesPlayed` events are delayed by the output latency (`outputLatency + baseLatency` of the AudioContext, at least 100 ms on touch devices since Safari reports no `outputLatency`), and pending ones are dropped on pause, stop and seek. Under More, Sync adjusts it in 20 ms steps (0–500, `localStorage` per device; Auto goes back to the measured value). Hiding the page (another tab, lock screen) pauses the score and metronomes. The first Play or metronome Start sets `navigator.audioSession.type = 'playback'` (Safari 16.4+) and plays a silent generated WAV through a media element (older iOS): iOS otherwise mutes Web Audio while the ring/silent switch is on silent. A moving cursor and highlighted notes follow playback; alphaTab only adds these overlay elements, their look is the `.study-score .at-*` rules in `portal.css` (without them they are invisible). Items without a score get a Web Audio metronome in the card (±1/±5 BPM).
- **Logging on the session page:** items with a `bpm` or `%` unit (case-insensitive) have an editable tempo field ("Played at … BPM" / "Speed … %"); Done / Hard / Easy / Skip log with source `session` (sent in the body) and the field's value. The field follows the metronome's BPM (once started), the score's playback tempo (`bpm` items, score open) or the speed % (`%` items with a score) until the user types their own number; clearing it hands it back. Items without a unit log no value. `/study`'s "Practice today" card only previews the session: a Start practice button and a Practise link per item to its card on the session page (no logging there, so values are never skipped).
- **Teacher view** `/study/log?track=<id>&since=YYYY-MM-DD`: the log filtered by track and date, with a table of each item practised since then (sessions, minutes, first → last value against its target) from `GET /study/logs/progress`.

## Advisor skill

`alfred-guitar-tutor` (`.claude/skills/alfred-guitar-tutor/`, pasted into Claude web) sets up the Guitar track (share, grade levels per skill area, current items, a first path) and runs the weekly review from `progress`, units, levels and the last review note, following [../advisors.md](../advisors.md). Reference files: `theory-spec.md`, `grades.md`.

## Not built yet

The other advisor skills (CS coach, interview coach, language tutor) and the language quota in the budget are later phases (see the study plan). The CS generator (`POST /study/plans/generate`) stays until the CS coach skill replaces it.
