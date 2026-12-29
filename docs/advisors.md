# Advisors: domain skills on top of Alfred

An advisor is a Claude skill that coaches one domain (guitar practice, finance, home upkeep...) using Alfred as its memory. Read this before writing or changing one. Built so far: `alfred-guitar-tutor` (study), `alfred-financial-advisor` (finance goals, loans and the emergency fund: [modules/finance-goals.md](modules/finance-goals.md); its skill text is guarded against personal data by a test) and the coaching review of `alfred-day-planning` (`coaching.md`: plans, priorities, habits, missing tasks; review notes tagged `planning-review`), plus `alfred-travel-advisor` (suggesting trips: Alfred stores the travel profile, the year's travel money, the free windows, trip ideas and the prices seen with their computed figures; the skill searches, compares and proposes, never books; method files `kids.md`, `seasons.md`, `deals.md`; review notes tagged `travel-review`; its text is guarded against personal data by the same test: [modules/travel.md](modules/travel.md#travel-profile-and-free-time)) and `alfred-trip-itinerary` (trips: Alfred stores who travels, what each place demands and the saved weather, and computes the suitability warnings; the skill researches only the unknown place fields and proposes fixes: [modules/travel.md](modules/travel.md)).

## The rule

**Facts and numbers live in Alfred; the method lives in a skill.**

- The backend stores facts, computes numbers with fixed rules (what is due, budgets, scores, warnings) and sends reminders. It never runs an LLM to decide what the user should do.
- The skill reads those facts through Alfred's MCP tools, asks, evaluates, proposes and writes back. It never invents a figure: every claim names its numbers and their period or source.
- The skill text is generic ("the user") and lives in this repo as `.claude/skills/alfred-<name>/SKILL.md`, pasted into Claude web from there. Personal facts and answers live only in Alfred (settings, `alfred_memory`, domain tables), never in the skill.
- Topic-specific method goes in reference files next to `SKILL.md`, loaded only when that topic comes up (the guitar tutor's `theory-spec.md` and `grades.md`).
- Where content must be exact, code produces it and the LLM only chooses: the guitar tutor writes a theory spec and Alfred's generator writes the notes; licks and songs come from a teacher, a file or the user's paste.

## Where information goes

| Kind of information | Where it goes |
|---|---|
| Code acts on it (thresholds, cadences, defaults, toggles) | **Settings** (`core.settings`, `/settings`) |
| Only an LLM reads it (facts about the user's life, preferences, constraints) | **Memory**, with the domain's `topic` |
| A record of one session (a review, a decision and why) | **Notes**, tagged `<domain>-review` |
| What matters to the user right now | **Focus** (`alfred_focus`): read it at the start of a session |
| Structured objects with their own logic | **Domain tables** |

The general rule for every store, with examples: [modules/memory.md](modules/memory.md).

`planning.conventions` stays a setting although only an LLM reads it: it comes back with every day plan, which suits standing scheduling rules.

## The five steps

Every advisor session has the same shape:

1. **Read** the domain's facts: objectives, logs, previous review notes, levels, relevant memories.
2. **Ask** only what is missing, and save the answers back to Alfred so the next session doesn't ask again. A fact about the user goes to `alfred_memory add` with `topic=<domain>` (`home`, `finance`, `guitar`, ...); the skill confirms each memory with the user before writing it.
3. **Evaluate** objectives against the data, citing the numbers. When no data exists, ask in the conversation; the backend has no checkpoint machinery.
4. **Propose** a plan or an adjustment; the user confirms before anything is written.
5. **Write** through MCP tools, plus a short review note (what was decided and why) the next session starts from.

## Review cadence

- Each advisor has a review cadence (study: `review_every_days` per track, 7 by default).
- The backend says when a review is due ("Review due: Guitar") in the reminder and the morning briefing; the last review note per track gives the date. Objectives are evaluated only at a review: a target reached on Tuesday is noticed at the next one.
- Reviews run in Claude web. Logging stays in Telegram and the portal.

## Data first, skill after

An advisor is only as good as what MCP can read and write. Each advisor's work starts with the tools its facts need (for the guitar tutor: tracks and levels, paths and units, progress since a date, the theory preview), then the skill.

## Storage

Learning advisors share the study tables (tracks, levels, plans and paths, practice items, logs, review notes): they are all "practise until an objective" ([modules/study.md](modules/study.md)). Domains whose plans have other shapes (finance goals, upkeep schedules, trips) keep their own tables (finance: `finance.loans`, `goals`, `goal_plans`); cross-advisor links go through facts, not shared tables.

## Adding an advisor

1. List the facts it needs and add the missing read and write tools (commands in `COMMAND_DEFINITIONS`, see [assistant-layer.md](assistant-layer.md)); restart the MCP container after deploying them.
2. Write `.claude/skills/alfred-<name>/SKILL.md` with frontmatter (`name`, a `description` saying when to use it), the ground rules, the first-session setup and the review flow; topic files beside it.
3. Store the review cadence and write a review note at the end of every review.
4. Keep personal data out of the skill and its reference files; synthetic examples only.
