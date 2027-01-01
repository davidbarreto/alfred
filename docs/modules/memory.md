# Memory, notes, focus and working memory

Which store holds what Alfred knows, when to use each, and what Claude and Telegram can do with them. Read this before touching any of them, or before a skill writes to one.

> **A memory is something true about the user. A note is something they wrote and want to keep. A focus is what matters right now.**

## Which one?

Take the first question that gets a yes:

| # | Question | Goes to | How |
|---|---|---|---|
| 1 | Is it something to do, or something at a time? | **Task** or **event** | `task`, `event` |
| 2 | Does a module already hold it (money, trips, places, contacts, shopping, practice)? | **That module** | its own command |
| 3 | Does code act on it (a threshold, a default, a toggle)? | **Setting** | portal `/settings` |
| 4 | Does it matter only now, for days and not months, and should it colour every answer? | **Focus** | `focus set` |
| 5 | Is it one fact about the user that should change answers they didn't ask about it for? | **Memory** | tell Alfred in chat, or `memory add` |
| 6 | Anything else worth keeping | **Note** | `note add` |

Focus and memory both fit something temporary. *"I'm on crutches for three weeks"* is a **fact**: a memory with `expires_days=21`. *"Take it easy this week, small tasks only"* is an **instruction for now**: a focus.

## The stores side by side

| | Memory | Note | Focus | Other working memory |
|---|---|---|---|---|
| Holds | One fact, one sentence | Text of any length, in the user's words | What matters now, one or two sentences | State a feature keeps between messages |
| Lasts | Until forgotten, or `expires_at` | Until archived | 31 days at most, end required | Hours or days, set by the feature |
| Written by | Alfred from chat, or Claude once confirmed | The user, or Claude when asked | The user, or Claude when agreed | Code only |
| In a chat reply | When it matches the message | When it matches the message | **Always** | **Always**, except markers |
| Changes by | Updating or forgetting it | Editing it | Setting the same name again | The feature |
| Table | `core.memories` | `organizer.notes` (Notion) | `core.working_memory`, key `focus:<name>` | `core.working_memory` |
| Portal | `/insights/memories` | `/notes` | `/insights/working-memory` | `/insights/working-memory` |

**Embeddings** (`core.embeddings`) are not another store: they are the index that finds memories, notes and tasks by meaning, and can be rebuilt.

## Examples

| The user says | Store | Saved as |
|---|---|---|
| "I prefer aisle seats" | Memory | `preference`, topic `travel`: "User prefers aisle seats" |
| "Casey is allergic to peanuts" | Memory | `relationship`, topic `health`: "User's son Casey is allergic to peanuts" |
| "I want to run a half marathon next year" | Memory | `goal`, topic `health` |
| "I'm staying at my parents' until the 20th" | Memory | `fact` with `expires_at` on the 20th |
| Ten minutes of thoughts about changing jobs | Note | The text as given. "User wants a remote job" may also become a memory |
| "Compare these three flats and keep it" | Note | The comparison |
| "We decided to wait with the car, because..." | Note | The decision and why, tagged `<domain>-review` when it comes from a review |
| "This week is all about interview prep" | Focus | `week`, until Sunday |
| "Until we fly, packing and bookings come first" | Focus | `trip`, until the departure day |
| "Low energy today, only small things" | Focus | `mode`, until tonight |
| "Call the dentist" | Task | Not a memory |
| "Dentist on Friday at 10" | Event | Not a memory |
| "The pharmacy closes at 20:00" | Place | Its opening hours |
| "Warn me at 80% of the budget" | Setting | Code acts on it |

### Brain dumps

Save the whole text as **one note**. Then:

1. Lasting facts in it become memories, one sentence each. Never copy the whole text into a memory.
2. Things to do become tasks.
3. The note stays as it is. It is the record, and recall still finds it.

## Focus

`focus` items are the part of working memory the user owns. Every active one goes into every chat reply, so keep about three, short.

- **Set:** `/focusset week Interview prep first, keep evenings light --expires_at 2026-03-15`. Setting the same name again replaces it.
- **List:** `/focuslist`. **Clear early:** `/focusclear week`. Otherwise it ends by itself.
- **Names** are one word. `week`, `trip` and `mode` cover most cases.
- **Limits:** 300 characters; an end is required, at most 31 days away. A bare date lasts through that day. What outlives that is a memory.
- `/focus` alone is another command (`assistant focus`): it recommends what to do next.
- Natural language doesn't set a focus yet: in Telegram, type the command.

## Other working memory

State that features keep for themselves. Don't write it by hand: changing it can break a running exercise or repeat a reminder.

| Key | Written by | Lasts | In chat replies |
|---|---|---|---|
| `language:pending` | Language practice: the exercise waiting for an answer | Until answered or `/stop` | Yes |
| `cs:context` | `cs context`: weak spots and recent activity | 4 hours | Yes |
| `reminder:*`, `calendar_notif:*`, `birthday_notif:*` | Reminders: "already sent" markers | Hours to days | No |
| `task_escalation_snooze:*` | Task snooze | The snooze days | No |

The markers are listed in `MARKER_PREFIXES` (`features/core/working_memory/keys.py`). **A feature that adds a marker adds its prefix there**, or the marker shows up in every chat reply. The chat asks for `exclude_markers=true`, which filters in SQL so that markers don't use up the row limit; `GET /core/working-memory` takes the same parameter.

Keys are unique and expired rows stay in the table, so a key that is written again needs `upsert`, not `create`.

## Reading

| Question | Use |
|---|---|
| "What do I know about X?", "did I write anything about X?" | `recall search`: memories, notes, tasks and travel notes, by meaning. The default |
| Everything known in one domain, e.g. at the start of an advisor session | `memory list` with `topic` |
| A fact by theme, memories only | `memory search` with `semantic=true` |
| A note you know exists | `note search` (keyword) |
| What matters right now | `focus list` |
| What a feature is holding (debugging) | `working_memory list` |
| Home or office address, opening hours | `place list` (home address: `--kind home`) or `place show` |
| Birthdays, phone numbers | `contact` |
| Money | `finance` |
| Trips and bookings | `travel_trip` |

`recall` doesn't search what a module holds (the last four rows). When it finds nothing, check the matching module before saying Alfred doesn't know.

## What Claude can do (MCP)

| Tool | Reads | Writes | Rule for writing |
|---|---|---|---|
| `alfred_memory` | Yes | Yes | Propose the sentence, save once confirmed or when asked to remember. Search first, and update a fact that changed |
| `alfred_note` | Yes | Yes | Only when the user asks. Skills may write their `<domain>-review` note |
| `alfred_focus` | Yes | Yes | Offer it when the user says what a period is about. Clear it when they say it's over |
| `alfred_recall` | Yes | No | |
| `alfred_working_memory` | Yes | No | Read-only on purpose |

**Claude doesn't receive the focus automatically**, unlike the chat: it has to call `alfred_focus list` before planning or advising.

The MCP server sends a short version of these rules as its instructions when a client connects (`mcp/app/instructions.py`). When a rule changes here, change it there too.

## What chat saves by itself

After a chat message, an LLM extracts facts, preferences, relationships, skills, goals and past experiences into memories (`MEMORY_EXTRACTION_PROMPT`). It leaves out plans, appointments and anything a module already tracks, and gives temporary states an expiry. A near-duplicate reinforces the existing memory instead of adding one. It never writes notes or focus items, and it is skipped during language practice.
