from typing import Any, Dict, List
from app.assistant.commands.schemas import CommandMetadata
from app.features.culture.constants import (
    EVENT_CATEGORIES, EVENT_STATUSES, FAVOURITE_KINDS, FAVOURITE_RATINGS, FAVOURITE_STATES,
)
from app.features.organizer.calendar_events.constants import EVENT_AVAILABILITIES, EVENT_PRESENCES
from app.features.location.places.constants import DEFAULT_KIND, PLACE_EFFORTS, PLACE_EXPOSURES, PLACE_KINDS
from app.features.organizer.tasks.schemas import TASK_CONTEXTS

_FAVOURITE_OVERVIEW = (
    "Favourites are the user's taste for concerts, stage and cinema. "
    f"kind: {'/'.join(FAVOURITE_KINDS)}. rating: {'/'.join(FAVOURITE_RATINGS)}. "
    f"state: {'/'.join(FAVOURITE_STATES)} (list default: everything not removed). "
    f"category (comma-separated, unset = any): {'/'.join(EVENT_CATEGORIES)}. family = true for children's or family taste. "
    "source=scout adds a suggestion for the user to confirm; love, avoid and family are only set when the user says so. "
    "Adding a name that exists updates it (the scout never does)."
)

_SHOW_OVERVIEW = (
    "Shows are concerts, stage and cinema the user was offered or booked (calendar events are the `event` command). "
    f"category: {'/'.join(EVENT_CATEGORIES)}. status: {'/'.join(EVENT_STATUSES)}; list also takes active (all but "
    "dismissed, the default) and all. Dates are YYYY-MM-DD, times HH:MM, on_sale YYYY-MM-DDTHH:MM, prices in EUR. "
    "Never invent a date or price. A show is the same when title, city and first day match: adding it again returns "
    "the existing one. Booking makes a travel visit and a calendar entry and reports clashes; Alfred never buys "
    "tickets. A run (until set) needs the date booked. The returned visit_id is the travel visit: when the trip is "
    "registered later, set that visit's trip with travel_visit update, never add a second visit."
)

_SHOW_FLAGS = {
    "--title": "title", "--category": "category", "--date": "date", "--time": "time", "--until": "until",
    "--city": "city", "--country": "country", "--venue": "venue", "--on-sale": "on_sale", "--book-by": "book_by",
    "--price": "price", "--seen": "seen", "--url": "url", "--reason": "reason", "--performers": "performers",
}

# --- Shared Flag Constants ---
FLAG_TAGS = {"-t": "tags", "--tags": "tags"}
FLAG_NOTES = {"-n": "additional_notes", "--notes": "additional_notes"}
FLAG_RECURRENCE = {"-r": "recurrence", "--repeat": "recurrence", "--recurrence": "recurrence"}
FLAG_STATUS = {"-s": "status", "--status": "status"}
FLAG_PRIORITY = {"-p": "priority", "--priority": "priority"}
FLAG_DUE = {"-d": "deadline", "--due": "deadline"}
FLAG_TITLE = {"-ti": "title", "--title": "title"}
FLAG_LIMIT = {"-lim": "limit", "--limit": "limit"}
FLAG_URGENCY = {"-u": "urgency", "--urgency": "urgency"}
FLAG_DAYS = {"-d": "days", "--days": "days"}
FLAG_LINKS = {"-l": "links", "--links": "links"}
FLAG_CONTENT = {"-c": "content", "--content": "content"}
FLAG_START = {"-s": "start", "--start": "start"}
FLAG_END = {"-e": "end", "--end": "end"}
FLAG_DURATION = {"-du": "duration", "--duration": "duration"}
FLAG_ESTIMATE = {"-est": "estimate", "--estimate": "estimate"}
FLAG_CONTEXT = {"-cx": "context", "--context": "context"}
FLAG_AVAILABLE_FROM = {"--from": "available_from", "--not-before": "available_from"}
FLAG_AVAILABLE = {"--available": "available"}
FLAG_LOCATION = {"--location": "location"}
FLAG_EVENT_AVAILABILITY = {"--availability": "availability"}
FLAG_EVENT_PRESENCE = {"--presence": "presence"}
FLAG_TRAVEL = {"--travel": "travel_minutes"}
FLAG_ROUTINE = {"--routine": "routine_id"}
# --location is the calendar's free-text location (sent to Google); --at links one of the user's places.
FLAG_AT_LOCATION = {"--at": "place_id"}

# --- Finance Flag Constants ---
FLAG_AMOUNT = {"-a": "amount", "--amount": "amount"}
FLAG_CATEGORY = {"-c": "category", "--category": "category"}
FLAG_MERCHANT = {"-m": "merchant", "--merchant": "merchant"}
FLAG_TXN_TYPE = {"-tp": "type", "--type": "type"}
FLAG_DATE = {"-d": "date", "--date": "date"}
FLAG_ACCOUNT = {"-acc": "account", "--account": "account"}
FLAG_PERIOD = {"-p": "period", "--period": "period"}
FLAG_FROM_DATE = {"-f": "from_date", "--from": "from_date"}
FLAG_TO_DATE = {"--to": "to_date"}
FLAG_CURRENCY = {"-cu": "currency", "--currency": "currency"}
FLAG_TOP_N = {"-n": "top_n", "--top": "top_n"}
FLAG_RECURRENCE_RULE = {"-r": "recurrence_rule", "--recurrence": "recurrence_rule"}

# --- Action-Specific Flag Compositions ---
FLAG_OCCURRENCE_DATE = {"-d": "occurrence_date", "--date": "occurrence_date"}

TASK_ADD_FLAGS = {
    **FLAG_DUE, **FLAG_PRIORITY, **FLAG_TAGS, **FLAG_RECURRENCE, **FLAG_ESTIMATE, **FLAG_CONTEXT, **FLAG_AVAILABLE_FROM,
}
TASK_LIST_FLAGS = {
    **FLAG_STATUS, **FLAG_DUE, **FLAG_PRIORITY, **FLAG_TAGS, **FLAG_LIMIT, **FLAG_CONTEXT, **FLAG_AVAILABLE,
}
TASK_UPDATE_FLAGS = {
    **FLAG_STATUS, **FLAG_DUE, **FLAG_PRIORITY, **FLAG_TITLE, **FLAG_URGENCY, **FLAG_TAGS,
    **FLAG_ESTIMATE, **FLAG_CONTEXT, **FLAG_AVAILABLE_FROM, **FLAG_RECURRENCE,
}

_EVENT_PLANNING_DETAILS = (
    f"Planning fields (series-wide, Alfred only, never sent to Google): availability = how much the event blocks, one of "
    f"{'/'.join(EVENT_AVAILABILITIES)} (unset: all-day events are free, timed ones blocked); presence = "
    f"{'/'.join(EVENT_PRESENCES)} (default in_person); place_id = one of the user's everyday places (alfred_place, "
    "id or name) the event happens at, so the client plans the trips there from the travel times between places; travel_minutes "
    "= one-way travel in minutes for an event with no location (default 0; with neither, in-person events "
    "get the assumed planning default); routine_id = an event-attached routine whose steps run around this event. "
    "Pass an empty availability, routine_id or place_id to clear it. location (free text) is the calendar's own "
    "location and is sent to Google; place_id never is, but when an event without invitees is linked and its location "
    "is empty (or still the previous location's), Alfred fills location with the location's address (else its name). Linked places are for frequent places only: for a one-off "
    "appointment set travel_minutes (ask the user), and mark online events remote. When the user says it is a place they "
    "go to often, create it first with alfred_place add (with --from travel times the user gives) and pass its id."
)
_EVENT_SKIP_DETAILS = (
    "id is the event id and date the day of the occurrence to leave out. Alfred only: the event in Google Calendar is "
    "untouched, so use it for a meeting you will not attend; the occurrence disappears from event lists, the day plan "
    "and reminders. The date must be a real occurrence of a recurring event. Undo with unskip; the skipped dates of a "
    "series are listed in its `skips`."
)
_EVENT_RESCHEDULE_DETAILS = (
    "Moves ONE occurrence of a recurring event without touching the series: id is the event id, date the day the series has "
    "that occurrence on (YYYY-MM-DD), start the new start (HH:MM on that day, or an ISO datetime to move it to another day) and "
    "end the new end (optional: the occurrence keeps its length). It is written through to Google Calendar as an exception of "
    "that instance, so attendees' calendars show it too; all-day occurrences cannot be moved. Use skip instead for a meeting "
    "you will not attend, update to change the whole series. A moved occurrence appears at its new time in lists, the day "
    "plan and reminders, and is listed in the series' `overrides`. Undo with unreschedule."
)
_EVENT_END_SERIES_DETAILS = (
    "id is the event id and date the first day the series no longer happens, so the last occurrence is the one before "
    "it. Past occurrences are kept. Replaces any UNTIL/COUNT of the rule and is written through to Google Calendar. "
    "Use delete instead to remove the whole series."
)
_TASK_CONTEXT_VALUES = "/".join(TASK_CONTEXTS)
_TASK_PLANNING_DETAILS = (
    f"Planning fields are optional and stay in Alfred only (never sent to Notion): estimate = minutes (whole number); "
    f"context = where it can be done, one of {_TASK_CONTEXT_VALUES}; available_from = not before this ISO date or "
    "datetime (a date alone means 00:00 local). Tags are plain names. When estimate or context is missing, ask "
    "the user and write the answers back with the update action. Pass an empty value to clear a field. "
    "recurrence is an RRULE (FREQ=DAILY/WEEKLY/MONTHLY/YEARLY, optional INTERVAL=N). A yearly or every-N-months "
    "task needs a deadline: it is due from available_from (default 14 days before) and completing it moves both "
    "on one cycle."
)
TASK_COMPLETE_FLAGS = {**FLAG_OCCURRENCE_DATE}
TASK_SNOOZE_FLAGS = {**FLAG_DAYS}

NOTE_ADD_FLAGS = {**FLAG_TAGS, **FLAG_LINKS, **FLAG_TITLE, **FLAG_CONTENT}

EVENT_LIST_FLAGS = {**FLAG_START, **FLAG_END, **FLAG_LIMIT}
EVENT_PLANNING_FLAGS = {
    **FLAG_EVENT_AVAILABILITY, **FLAG_EVENT_PRESENCE, **FLAG_TRAVEL, **FLAG_ROUTINE, **FLAG_AT_LOCATION,
}
EVENT_ADD_FLAGS = {
    **FLAG_START, **FLAG_END, **FLAG_DURATION, **FLAG_RECURRENCE, **FLAG_NOTES, **FLAG_TAGS, **FLAG_LOCATION,
    **EVENT_PLANNING_FLAGS,
}
EVENT_UPDATE_FLAGS = {
    **FLAG_TITLE, **FLAG_START, **FLAG_END, **FLAG_RECURRENCE, **FLAG_NOTES, **FLAG_TAGS, **FLAG_LOCATION,
    **EVENT_PLANNING_FLAGS,
}

TXN_ADD_FLAGS = {**FLAG_AMOUNT, **FLAG_CATEGORY, **FLAG_MERCHANT, **FLAG_TXN_TYPE, **FLAG_DATE, **FLAG_ACCOUNT, **FLAG_CURRENCY, **FLAG_NOTES}
TXN_LIST_FLAGS = {
    **FLAG_CATEGORY, **FLAG_MERCHANT, **FLAG_TXN_TYPE, **FLAG_ACCOUNT, **FLAG_FROM_DATE, **FLAG_TO_DATE, **FLAG_PERIOD,
    **FLAG_LIMIT, **FLAG_CURRENCY, **FLAG_TAGS, "--tags-mode": "tags_mode",
    **FLAG_AMOUNT, "--min-amount": "min_amount", "--max-amount": "max_amount", "--search": "search",
}
TXN_TAG_FLAGS = {"--add": "add", "--remove": "remove"}
TXN_UPDATE_FLAGS = {**FLAG_AMOUNT, **FLAG_CATEGORY, **FLAG_MERCHANT, **FLAG_TXN_TYPE, **FLAG_DATE, **FLAG_ACCOUNT, **FLAG_CURRENCY, **FLAG_NOTES}

BUDGET_SET_FLAGS = {**FLAG_CATEGORY, **FLAG_AMOUNT}
BUDGET_STATUS_FLAGS = {**FLAG_CATEGORY, **FLAG_PERIOD}

SPENDING_REPORT_FLAGS = {**FLAG_CATEGORY, **FLAG_MERCHANT, **FLAG_ACCOUNT, **FLAG_PERIOD, **FLAG_FROM_DATE, **FLAG_TO_DATE}
SPENDING_AVERAGE_FLAGS = {**FLAG_CATEGORY, **FLAG_PERIOD, **FLAG_FROM_DATE, **FLAG_TO_DATE}
SPENDING_TOP_FLAGS = {**FLAG_CATEGORY, **FLAG_PERIOD, **FLAG_FROM_DATE, **FLAG_TO_DATE, **FLAG_TOP_N}
SPENDING_TAGS_FLAGS = {
    **FLAG_PERIOD, **FLAG_FROM_DATE, **FLAG_TO_DATE, **FLAG_TOP_N, **FLAG_CURRENCY, **FLAG_TAGS, "--tags-mode": "tags_mode",
}
FLAG_GROUP_BY = {"--group-by": "group_by"}
SERIES_FLAGS = {
    **FLAG_PERIOD, **FLAG_FROM_DATE, **FLAG_TO_DATE, **FLAG_CURRENCY, **FLAG_GROUP_BY, **FLAG_CATEGORY, **FLAG_ACCOUNT,
}
FLAG_LOAN = {
    "--name": "name", "--lender": "lender", "--principal": "principal", "--rate": "annual_rate", "--apr": "apr",
    "--start": "start_date", "--term": "term_months", "--payment": "monthly_payment",
    "--fee": "early_repayment_fee_percent", "--notes": "notes", "--balance-left": "balance_left",
    "--balance-as-of": "balance_as_of", "--recurring-id": "payment_recurring_id",
    "--payment-category-id": "payment_category_id", "--payment-merchant": "payment_merchant_pattern",
}
FLAG_GOAL = {
    "--name": "name", "--kind": "kind", "--target": "target_amount", "--target-date": "target_date",
    "--account-id": "account_id", "--loan-id": "loan_id", "--priority": "priority", "--notes": "notes",
    "--status": "status",
}
BALANCE_FORECAST_FLAGS = {**FLAG_PERIOD, **FLAG_FROM_DATE, **FLAG_TO_DATE, **FLAG_ACCOUNT}

# --- Shopping Flag Constants ---
FLAG_STORE = {"-st": "store", "--store": "store"}
FLAG_QUANTITY = {"-q": "quantity", "--quantity": "quantity"}
FLAG_UNIT = {"-u": "unit", "--unit": "unit"}

SHOPPING_ADD_FLAGS = {**FLAG_CATEGORY, **FLAG_PRIORITY, **FLAG_QUANTITY, **FLAG_UNIT, **FLAG_STORE, **FLAG_NOTES}
SHOPPING_LIST_FLAGS = {**FLAG_STATUS, **FLAG_CATEGORY, **FLAG_PRIORITY, **FLAG_LIMIT}
SHOPPING_UPDATE_FLAGS = {**FLAG_TITLE, **FLAG_CATEGORY, **FLAG_PRIORITY, **FLAG_QUANTITY, **FLAG_UNIT, **FLAG_STATUS}
WISHLIST_ADD_FLAGS = {**FLAG_CATEGORY, **FLAG_NOTES}
WISHLIST_LIST_FLAGS = {**FLAG_CATEGORY, **FLAG_LIMIT}

FLAG_ROUTINE_NAME = {"--name": "name"}
ROUTINE_FIELD_FLAGS = {
    **FLAG_ROUTINE_NAME, "--description": "description", "--active": "active",
    "--rule": "recurrence_rule", "--starts": "starts_on",
}
ROUTINE_STEP_FLAGS = {
    **FLAG_TITLE, "--duration": "duration_minutes", "--anchor": "anchor", "--offset": "offset_minutes",
    "--window-start": "window_start", "--window-end": "window_end", **FLAG_CONTEXT, "--location": "location",
    "--note": "checklist_note_id", "--position": "position",
}
_ROUTINE_KIND_RULE = (
    "A routine is either event-based (no recurrence rule; attach it to calendar events) or scheduled "
    "(recurrence_rule + starts_on); a routine cannot change kind while its steps or attached events do not fit."
)
_ROUTINE_OVERVIEW = (
    "Routines are daily-life rhythm, not tasks: no done state, never notify, never contain travel (use the event's "
    "travel_minutes). " + _ROUTINE_KIND_RULE + " recurrence_rule is an RRULE such as FREQ=DAILY or "
    "FREQ=WEEKLY;BYDAY=MO,TU (COUNT/UNTIL honoured); starts_on is its first date (YYYY-MM-DD)."
)
_ROUTINE_STEP_DETAILS = (
    "Timing is exactly one form. Event-based routines: anchor (start or end of the event) + offset_minutes "
    "(negative = before the anchor). Scheduled routines: window_start + window_end as HH:MM; the step happens "
    "inside that window and the planner places it, and a window exactly as long as duration_minutes is a fixed "
    f"time. duration_minutes is a whole number of minutes. context is one of {'/'.join(TASK_CONTEXTS)}. location is "
    "free text. note = id of a note used as the step's checklist. position defaults to the end. "
    "Empty values clear optional fields."
)

ACTIVITY_FIELD_FLAGS = {
    **FLAG_TITLE, "--min": "min_minutes", "--max": "max_minutes", **FLAG_CONTEXT, "--target": "target_per_week",
    **FLAG_TAGS,
}
_ACTIVITY_DETAILS = (
    "Activities are optional gap fillers, not tasks: no deadline, no done state, never escalated or notified. "
    f"min_minutes and max_minutes are the usual length in minutes; context is one of {'/'.join(TASK_CONTEXTS)}; "
    "target_per_week is a soft wish such as 3 for the gym that only shapes suggestions and is never enforced; "
    "categories are tags (comma-separated plain names). Use a recurring task instead when skipping it counts as a miss."
)
PLACE_FIELD_FLAGS = {
    "--kind": "kind", "--city": "city", "--country": "country", "--address": "address", "--maps": "maps_url",
    "--coords": "coordinates", "--hours": "opening_hours", "--sells": "sells", "--notes": "notes", "--active": "active",
    "--from": "travel_from", "--everyday": "everyday", "--min-age": "min_age", "--min-height": "min_height_cm",
    "--step-free": "step_free", "--stroller-ok": "stroller_ok", "--effort": "effort", "--exposure": "exposure",
    "--visit-minutes": "visit_minutes", **FLAG_TAGS,
}
PLACE_LIST_FLAGS = {
    "--view": "view", "--kind": "kind", "--city": "city", "--country": "country", "--sells": "sells", "--tag": "tag",
    "--min-grade": "min_grade", "--ungraded": "ungraded", "--all": "all", **FLAG_LIMIT, "--offset": "offset",
}
PLACE_LOOKUP_FLAGS = {"--city": "city", "--country": "country"}
_PLACE_DETAILS = (
    "One place table for everything: the user's everyday places (home, work, school, gym, the shops they use) and "
    "the places of trips and outings (hotels, restaurants, sights). kind is one of "
    f"{', '.join(PLACE_KINDS)} (default {DEFAULT_KIND}; school also covers classes and courses, sports a pool, pitch "
    "or club, mall a shopping centre, variety_store a bazaar-style shop with household goods, tools and gear, "
    "hardware_store DIY, health a doctor, dentist or clinic, playground also an indoor play centre, venue concerts, "
    "theatre or cinema, hotel any stay, transport an airport, station or ferry terminal, activity a tour or class, attraction a sight or viewpoint). Only one place can "
    "be home, and the office or workplace is kind work, so find it with list --kind work instead of guessing its name. "
    "city is a city name or id (default the home city, the Home place's); a new city needs country too. "
    "everyday (true/false) says whether the place is one of the user's everyday places (shown in the day plan, the "
    "event --at picker, the sells search); it defaults to true for home, work, school, gym, sports, the shop kinds "
    "for daily needs, health and playground, false for hotel, activity, museum and attraction, and must be given for "
    "the rest (restaurant, cafe, shop, park, venue, transport, other): ask the user. Home is always everyday. sells (everyday "
    "only) is a comma-separated list of shopping category names (what the shop is good for). tags are travel tags "
    "(comma-separated; passing them replaces the list). hours is text such as 'mon-fri 08:00-20:00; sat 09:00-13:00, "
    "15:00-19:00; sun closed; holidays closed': days are mon..sun, ranges (mon-fri), lists (mon,wed), daily or "
    "holidays; a missing day means unknown. maps is a Maps link for the user. coords is 'latitude, longitude' such as "
    "'41.1579, -8.6291' (the weather is looked up at a place's coordinates; when empty they are read from the Maps "
    "link if it has any). An empty value clears an optional field. "
    "A place is named by id or name: everyday places first, then the places in --city (default the home city); "
    "a name found in several cities is refused with the candidates (use the id). "
    "When the user adds or edits a shop you may search the web for its opening hours: show what you found with the "
    "source and save them only after the user confirms. Alfred itself never searches. Never estimate travel minutes "
    "from addresses: ask the user. from (everyday only) sets door-to-door minutes to this place as "
    "origin:mode=minutes[,mode=minutes][;...], e.g. home:metro=20,foot=35;office:car=10 (home is the Home place; "
    "each origin must already be a place; two-way unless the reverse is saved too; saving the same origin and mode "
    "again updates the minutes). show lists the travel times from and to the place, its grade, visits and stays. "
    "What a place demands of the people who go there, for checking a trip's visits against who travels (every one "
    "optional; empty = unknown, which never warns, so leave a field out rather than guess): min_age (whole years; 18 = "
    "adults only), min-height (cm), step-free (true if reachable without stairs), stroller-ok (true if strollers are "
    f"allowed inside), effort ({'/'.join(PLACE_EFFORTS)}: walking, stairs, hills), exposure ({'/'.join(PLACE_EXPOSURES)}) "
    "and visit-minutes (a typical visit). Save them from an official source after the user confirms, not tags."
)
PLANNING_SETTINGS_FLAGS = {
    "--wake": "wake_time", "--sleep": "sleep_time", "--work-target": "work_target_minutes",
    "--work-windows": "preferred_work_windows", "--workdays": "workdays", "--work-tag": "work_tag", "--office-tag": "office_tag",
    "--office-days": "office_days_per_week", "--office-min": "office_min_minutes", "--conventions": "conventions",
    "--travel": "travel_times", "--default-travel": "default_travel_minutes", "--walk-tolerance": "walk_tolerance_minutes",
    "--backlog-days": "backlog_stale_days", "--due-days": "due_lookahead_days", "--study-items": "study_items_per_plan",
    "--assumed-estimate": "assumed_estimate_minutes", "--shopping-run": "shopping_run_minutes",
}
_PLANNING_SETTINGS_DETAILS = (
    "wake_time and sleep_time are HH:MM; work_target_minutes is the daily work target in minutes (default 480); "
    "preferred_work_windows is a comma-separated list like 10:00-14:00,16:00-18:00; workdays is a comma-separated "
    "list of mon,tue,wed,thu,fri,sat,sun (default mon-fri) and days outside it get a work target of 0; work_tag (default work) and "
    "office_tag (default office) name the event tags that count as work time and office days; office_days_per_week "
    "(1-7) turns the office section on and office_min_minutes is the minimum length of an event to count as an "
    "office day; conventions is free text (max 2000 characters) with the user's standing planning rules, returned in "
    "the preferences of every day plan get so each client applies them without being told again; travel_times lists door-to-door minutes between two places by each mode, written [origin>]place:mode=minutes[,mode=minutes];... "
    "where the origin defaults to home (e.g. office:metro=50,car=20;office>school:car=20,walk=10; up to 60 entries, empty resets; the list replaces every travel time). Places are locations: a name that is not one yet becomes a new location. "
    "A trip counts both ways unless the reverse is listed too. They come back once per day plan get in the preferences as [{origin, place, mode, minutes}]: the map clients "
    "route each day with. "
    "default_travel_minutes (default 30, 0 turns it off) is the one-way travel assumed for a trip with no saved travel time "
    "(and for an in-person event with no location and no travel_minutes); walk_tolerance_minutes (default 10) is how many more "
    "minutes walking may take than the fastest public transport and still be the mode to pick. "
    "backlog_stale_days (default 60), due_lookahead_days (3), study_items_per_plan (5), assumed_estimate_minutes (30) "
    "and shopping_run_minutes (45) shape what a day plan lists and assumes; empty resets them to the default. "
    "Unset values switch the related section off."
)
_DAY_PLAN_GET_DETAILS = (
    "date is the first local day (YYYY-MM-DD, default today), days is 1-7 (default 1), work_minutes overrides the "
    "daily work target for this request (0 for a day off). Alfred only gathers facts; it never schedules or notifies, "
    "and free slots are not returned: derive gaps from the timeline. All datetimes carry their UTC offset; timezone is "
    "the display zone. With days=1 the day's fields sit at the top level, otherwise under days[]. "
    "Per day: timeline (events with availability/presence/notification_profile and location (place_id when the event "
    "is at one of the user's places), routine_step entries around events, travel blocks of events with no location, sorted; overlaps are "
    "only reported in warnings), routine_blocks (steps of scheduled "
    "routines with a duration and a window, fixed=true when the window is exactly the duration), all_day, work "
    "(target, committed by events tagged with the work tag plus the saved work blocks and saved task blocks of work-tagged tasks, missed blocks excluded, overlaps counted once, remaining, preferred windows). Once per request: "
    "preferences; overdue_tasks; due_tasks (deadline in the range or the next 3 days; you choose the day); "
    "recurring_tasks (with due_dates, or flexible=true when no specific day); backlog_tasks (undated open tasks, "
    "the pool for placing work without a date); study (open items of active plans plus language quota progress); "
    "shopping (omitted when nothing to buy); office (only when configured: goal, planned_this_week, days_left_in_week "
    "counted from the first date through Sunday); warnings. Tasks not yet available (available_from after the range) "
    "are left out. light/aware events are droppable, important/cant_miss are not. Missing estimates and contexts are "
    "assumed (30 min, anywhere) and listed in warnings: ask the user and write answers back with the task update action. "
    "Events at a location get no travel blocks: you choose the route (which places in which order, a stop at home between "
    "two of them, none between two events at the same place) and the mode, and save each leg as a transport block. "
    "Look each leg up in preferences.travel_times, the map of every saved route (Home is 'home', other places their "
    "location name in lowercase; a route counts both ways unless the reverse is saved): pick the fastest public transport "
    "unless walking is within walk_tolerance_minutes, car only when it is the only option, and offer the car when it is "
    "much faster (about 15 min or more). A leg with no saved route gets default_travel_minutes as an assumption: ask "
    "the user and offer to save it; warnings list located places with no route from Home. Events with no location get "
    "derived blocks from their own travel_minutes ('Travel to X' / 'Travel home from X'). With neither, "
    "default_travel_minutes is assumed: the block has assumed=true and warnings say so; treat it as a question for the "
    "user (link a location, set the event's travel minutes, or mark it remote or free), not a fact."
)

_STUDY_PATH_DETAILS = (
    "path is a JSON object: {\"track\": track id or name, \"title\", \"goal\", \"priority\": low|medium|high, \"tags\": [...], "
    "\"units\": [{\"title\", \"objective\", \"concept\" (markdown), \"material\" (markdown), \"items\": [...]}, ...] in order, "
    "\"items\": [...] path-wide items (no unit: active in every unit, e.g. a warm-up or the song the path builds towards)}. "
    "An item is {\"description\", \"kind\": one_shot|drill|maintenance, \"role\": warmup|exercise|application, \"minutes\", "
    "\"cadence_rule\" (drills: FREQ=DAILY, FREQ=WEEKLY;BYDAY=MO,WE,FR), \"objective\", \"target\", \"comparator\": >=|<=, "
    "\"target_unit\": bpm|%|min|grade|count, \"material\", \"url\", \"source_type\", \"reason\"}. "
    "Units start locked; when the path goes live (it fits its track's share, else it waits in the backlog with the reason) "
    "the first unit becomes current. Only the current unit's items and path-wide items are practised; locked units cost nothing."
)

_THEORY_SPEC_DETAILS = (
    "spec is `key: value` lines (newline-separated), the same text an item's ```theory material block holds; items with "
    "a bad block are refused. kind: scale (key, scale: major|ionian|dorian|phrygian|lydian|mixolydian|aeolian|"
    "natural-minor|locrian|harmonic-minor|melodic-minor|pentatonic-major|pentatonic-minor|blues; system: 3nps with "
    "position = start fret on the lowest string, position = a 4-fret box from that fret, or caged with shape C|A|G|E|D), "
    "arpeggio (key, chord: maj|min|dim|aug|maj7|m7|7|m7b5|dim7; strings like 3-1 = one note per string sweep from "
    "position, or system position|caged), arpeggio-progression (chords: Am7 D7 Gmaj7 Cmaj7, beats_per_chord, position: "
    "changes arpeggio exactly on the chord change, starting each chord on its nearest tone), chromatic (pattern: 1234, "
    "1324..., position, strings). Common: sequence straight|3rds|4ths|groups-3|groups-4, direction up|down|up-down, "
    "subdivision quarters|8ths|triplets|16ths|sextuplets, tempo (BPM), title, strings (default 6-1). Standard tuning. "
    "Check the returned tab before writing the spec to an item; never write notes yourself."
)

_DAY_PLAN_SAVE_DETAILS = (
    "days is a JSON string: a list of {\"date\": \"YYYY-MM-DD\", \"items\": [...], \"notes\": \"why / intent for that day only\"}. "
    "Each item is {\"start\": ISO datetime WITH UTC offset, \"end\": ISO datetime with offset, \"kind\": one of "
    "event/task/study_item/activity/routine_step/routine_block/work/transport/meal/break/other, \"ref_id\": id of the row it refers to (or null), "
    "\"title\": text, \"note\": optional text}. ref_id kinds: event=calendar event id, task=task id, study_item=study plan "
    "item id, routine_step and routine_block=routine step id, activity=activity id. Free-form kinds take no ref_id: work (focused work "
    "that is not a specific task, counts toward the day's committed work time), transport (a commute or trip leg such as home to office or "
    "metro to school; use it for travel that is NOT already a derived travel block of the timeline, such as the commute of an office "
    "day that has no event yet), meal, break and other. Choose the kind by what the block is: ANY eating block (breakfast, lunch, dinner, snack, eat, have lunch) "
    "is kind meal, never break; break is only a pause to rest with no meal in it (coffee, walk, nap, stretch); other is for what fits none of the kinds. "
    "A saved block may carry missed=true: the user marked it as not done (the task stays open, it is not done or overdue because of it). "
    "A block may instead carry done=true (the user confirmed it; marking one clears the other). Blocks with neither flag whose end has "
    "passed are unmarked: do not assume they happened. "
    "Missed blocks do not count as committed work; when you re-plan that task for another day, place it once there and do not treat the "
    "missed block as a second occurrence. "
    "Every block must start on its date (local). Only the dates in the call get a new version; other dates are untouched. "
    "Typical flow: day_plan get for the week, propose, create office events once accepted, save with per-day notes; later "
    "get_saved for the range, modify and save the changed days again (for a small change use edit instead of resending whole days). "
    "The response lists only id, plan_date, version and block count per date, not the blocks."
)

_DAY_PLAN_EDIT_DETAILS = (
    "Changes part of days that are already saved without resending them. days is a JSON string: a list of "
    "{\"date\": \"YYYY-MM-DD\", \"replace_from\": \"HH:MM\", \"replace_to\": \"HH:MM\", \"items\": [...], \"notes\": optional}. "
    "Every block of that date whose start is in [replace_from, replace_to) (local time) is removed and replaced by items (same shape as in "
    "save; an empty list just removes them). All other blocks, including their done/missed flags, are kept. notes replaces the day's notes "
    "when given. Each edited date gets a new version, like save, and must already have an active saved plan. Several dates can "
    "be edited in one call (e.g. the same slice on Mon-Thu, with items per date). Returns id, plan_date, version and block count per date."
)

_DAY_PLAN_REVIEW_DETAILS = (
    "from is YYYY-MM-DD and to defaults to from + 6 days (a week). Counts, per planned thing in the active saved plans of the range "
    "(calendar events are left out), how often it was planned, done, missed, unmarked (ended without any mark: not known to have "
    "happened) or upcoming, plus the dates it was missed. Worst first. Use it to plan the next week instead of loading every saved day."
)

_DAY_PLAN_MISS_DETAILS = (
    "Use this when the user says they did not do something that was planned (\"I skipped training today\"), instead of "
    "saving the day again: it only flags the block (missed=true) in the day's active saved plan and creates no new version. "
    "date is the plan's day (YYYY-MM-DD). Identify the block with ref_id (kind defaults to task; use the same kind as in the "
    "saved plan) or with part of its title for free-form blocks; start (HH:MM, local) picks one when the same thing is planned "
    "twice that day. The task itself is not touched: it stays open and can be placed on another day. unmiss undoes it. "
    "done flags a block as done in the same way (and clears a missed mark); undone removes the done flag."
)

# --- Travel ---
_TRAVEL_FORMATS = (
    "Dates are YYYY-MM-DD; date-times are ISO local wall time (2026-12-17T06:30) read in the matching IANA zone "
    "(Europe/Lisbon). Ids come from the list/get actions. An empty value clears an optional field."
)
_TRIP_OVERVIEW = (
    "A trip is a journey with dates, legs (flights, trains, ...), stays (hotels) and visits (museums, dinners). "
    "tags describe the trip (Family, Work); finance_tags is a comma-separated list of finance tags stamped on expenses "
    "dated within the trip. " + _TRAVEL_FORMATS
)
_LEG_OVERVIEW = (
    "A leg is one flight, train, bus, ferry or car ride of a trip. mode is one of flight/train/bus/ferry/car/other. "
    "departs and arrives are the local wall times at origin and destination with their own zones (departs_tz, "
    "arrives_tz), so both zones are required. from_code/to_code are IATA airport codes; ref is the booking code (PNR), "
    "url the booking link. " + _TRAVEL_FORMATS
)
_TRAVELER_OVERVIEW = (
    "A traveller is one person on a trip: label is free text (child, grandmother; a name is never required), age is "
    "the age on the trip or birth_year the year of birth (then the age is worked out on the trip's start date; give one "
    "of them, not both; an empty value clears it). needs is a comma-separated list of wheelchair, stroller, "
    "limited_walking, no_stairs, heat_sensitive, no_heights; sending needs replaces the list, an empty value clears it. "
    "trip is an id, a name or next. The trip's free-text travelers field stays for display: fill both."
)
_IDEA_OVERVIEW = (
    "A trip idea is a trip not yet booked, kept apart from trips. status: idea, shortlisted, booked (only through book "
    "<id> <trip>), dropped (with a reason). Where: --cities (comma-separated ids or names; a name in several countries is "
    "refused) and/or --region. When: --from/--to (a window, YYYY-MM-DD) with --nights-min/--nights-max, or --season "
    "(winter, spring, summer, autumn) with --year. strategy: plan (default), price_target (book when the whole trip costs "
    "at most --target-price EUR), budget_first (the budget is fixed, the destination open) or below_normal (book when "
    "--target-discount percent under the normal price). --travelers is free text picked from the travel profile's people; "
    "--budget is the confirmed trip budget, --estimate with --breakdown and --estimated-on (the day the prices were seen) "
    "the cost estimate. --airports, --max-hours, --direct-only, --likes, --dislikes, --profile-notes override the profile "
    "for this idea only; an empty value goes back to the profile's. --tags are trip tags. Passing --cities or --tags "
    "replaces the list. get returns the effective_profile (each value and whether it comes from the idea or the profile) "
    "and the price figures. price logs one observation with --flights, --stay and/or --other in EUR (the total is their "
    "sum), --depart/--return, --date (default today), --city, --source (google_flights_alert, booking, web, user, "
    "travelpayouts), --url, --note; prices lists them with the figures: lowest, latest, normal price (the median of "
    "comparable observations, none under 5) and whether the target is met. Alfred never searches or books: the skill "
    "does the searching and records what it found."
)
_PROFILE_OVERVIEW = (
    "The travel profile holds the defaults every trip idea starts from: people who may travel (one per line, relation and "
    "birth year, ages computed), departure airports (IATA, in order), the longest flight with and without kids (0 = no "
    "limit), direct flights only, likes, dislikes and notes. get also returns the year's travel money (the monthly "
    "budget on the finance tag 'travel' times 12, minus this year's spend and what upcoming trips still cost), trips and "
    "nights per year, the season split of the last three years and the free windows of the next 12 months: school "
    "breaks (calendar events tagged 'school holidays'), days off (all-day events tagged 'pto', or 'pto <name>' for someone else's) and long weekends from "
    "public holidays, each with the days off it would take. Values to set are text; an empty value clears one; "
    "a literal \\n in a one-line value separates lines. pto takes start and end (YYYY-MM-DD)."
)
_STAY_OVERVIEW = (
    "A stay is a lodging period. Give place (an existing place, id or name) or hotel (a name, with optional city/country/"
    "maps_url, reused if a place with that name and city exists; a new hotel goes in city and country, or the home "
    "city when neither is given). check_in/check_out are local wall times at the hotel "
    "in its zone (tz); grade is 1-5 after the stay. trip is optional (a weekend away needs no trip). " + _TRAVEL_FORMATS
)
_VISIT_OVERVIEW = (
    "A visit is one occurrence of going to a place: status planned/visited/missed, optional trip, date and time "
    "(HH:MM, real for a reservation or approximate to order the day). A planned visit with no trip is the wishlist. "
    "place is an id or a name: a name reuses an existing place (everyday places and the home city first, or the given "
    "city) or creates one of the given kind (default other) in city and country, or the home city when neither is "
    "given. A local outing to grade is simpler with alfred_place grade. grade 1-5 only for a visited visit. " + _TRAVEL_FORMATS
)
_LINK_OVERVIEW = (
    "A link is a saved web address (official site, tips, Instagram or TikTok page, video, article, booking page) owned by "
    "exactly one trip, place, city or country: pass one of trip, place, city, country, each an id or a name. A city name "
    "that exists in several countries is refused with the list of countries (add country to pick one). kind is guessed "
    "from the domain (website, instagram, tiktok, video, article, map, booking, other) unless given; the title and a "
    "thumbnail are fetched from the page. A city's links also show on its places and trips, a country's on trips there."
)
_TRAVEL_LINK_DETAILS = (
    "Links a finance transaction (by id) to this item as what paid for it; one transaction can be linked to several items "
    "and counts once in the trip total. Transfers can't be linked. Costs are derived from the linked transactions."
)

TRIP_FLAGS = {
    "--start": "start", "--end": "end", "--travelers": "travelers", "--preferences": "preferences",
    "--notes": "notes", "--finance-tags": "finance_tags", **FLAG_TAGS, "--checklist-note": "checklist_note",
    "--album": "album",
}
LEG_FLAGS = {
    "--from": "origin", "--to": "destination", "--from-code": "origin_code", "--to-code": "destination_code",
    "--departs": "departs", "--arrives": "arrives", "--departs-tz": "departs_tz", "--arrives-tz": "arrives_tz",
    "--carrier": "carrier", "--number": "number", "--ref": "booking_ref", "--url": "booking_url", "--seat": "seat",
    "--notes": "notes",
}
PROFILE_FLAGS = {
    "--people": "people", "--airports": "airports", "--max-hours-kids": "max_hours_kids",
    "--max-hours-adults": "max_hours_adults", "--direct-only": "direct_only", "--likes": "likes",
    "--dislikes": "dislikes", "--notes": "notes",
}
TRAVELER_FLAGS = {"--age": "age", "--birth-year": "birth_year", "--needs": "needs"}
STAY_FLAGS = {
    "--place": "place", "--hotel": "hotel", "--city": "city", "--country": "country", "--maps-url": "maps_url",
    "--check-in": "check_in", "--check-out": "check_out", "--tz": "tz", "--ref": "booking_ref", "--url": "booking_url",
    "--notes": "notes", "--grade": "grade", "--trip": "trip",
}
IDEA_FLAGS = {
    "--cities": "cities", "--region": "region", "--from": "from", "--to": "to", "--nights-min": "nights_min",
    "--nights-max": "nights_max", "--season": "season", "--year": "year", "--strategy": "strategy",
    "--target-price": "target_price", "--target-discount": "target_discount_pct", "--travelers": "travelers",
    "--budget": "budget", "--estimate": "estimate", "--breakdown": "estimate_breakdown", "--estimated-on": "estimated_on",
    "--notes": "notes", "--tags": "tags", "--source": "source", "--airports": "airports", "--max-hours": "max_flight_hours",
    "--direct-only": "direct_only", "--likes": "likes", "--dislikes": "dislikes", "--profile-notes": "profile_notes",
}
IDEA_PRICE_FLAGS = {
    "--flights": "flights", "--stay": "stay", "--other": "other", "--depart": "depart", "--return": "return",
    "--date": "date", "--city": "city", "--source": "source", "--url": "url", "--note": "note",
}
LINK_FLAGS = {
    "--trip": "trip", "--place": "place", "--city": "city", "--country": "country", "--idea": "idea", "--title": "title", "--kind": "kind",
    "--notes": "notes", "--url": "url",
}
VISIT_FLAGS = {
    "--trip": "trip", "--date": "date", "--time": "time", "--status": "status", "--grade": "grade", "--notes": "notes",
    "--kind": "kind", "--city": "city", "--country": "country", "--place": "place",
}
VISIT_LIST_FLAGS = {
    "--trip": "trip", "--place": "place", "--status": "status", "--no-trip": "no_trip", "--from": "date_from",
    "--to": "date_to", **FLAG_LIMIT, "--offset": "offset",
}

_MEMORY_EXPIRY_DETAILS = (
    "For a temporary fact give expires_days (from now) or expires_at (ISO date or date-time, local; "
    "a bare date lasts through that day), not both."
)
_MEMORY_ADD_DETAILS = (
    "category: fact, preference, relationship, skill, episodic or goal. topic: one word for the domain "
    "(home, planning, finance, health...). importance: 0 to 1, default 0.5. " + _MEMORY_EXPIRY_DETAILS + " "
    "The reply says whether it was created; if not, an existing memory was reinforced and keeps its text "
    "(update it when the fact changed)."
)

_FOCUS_SET_DETAILS = (
    "name: one word for the slot (week, trip, mode); setting it again replaces the item. content: one or two short "
    "sentences, at most 300 characters. An end is required, at most 31 days away: expires_days (from now) or expires_at "
    "(ISO date or date-time, local; a bare date lasts through that day), not both. Keep about three items at most. "
    "A lasting fact is a memory, a longer text is a note."
)


COMMAND_DEFINITIONS = {
    "task": {
        "add": {
            "description": "Create a new task with optional deadline, priority, tags, or recurrence",
            "details": _TASK_PLANNING_DETAILS,
            "aliases": ["/taskadd", "/t", "/ta", "/task"],
            "nl_triggers": [
                "add a task to", "add a task:", "create a task to", "create a task:",
                "create a task.", "create the task", "new task:", "task:",
            ],
            "flags": TASK_ADD_FLAGS,
            "requires_args": True,
            "arg_keys": ["title"]
        },
        "list": {
            "description": "List tasks with optional filters by status, priority, tags, or deadline",
            "details": (
                f"Extra filters: context ({_TASK_CONTEXT_VALUES}); available=true keeps only tasks whose "
                "available_from is unset or already past. Each task shows its estimate_minutes, context and "
                "available_from when set."
            ),
            "aliases": ["/tasklist", "/tl", "/list", "/tasks"],
            "nl_triggers": [
                "what are my pending tasks", "show me my to-do list", "show my to-do list",
                "what do i have to do today", "list my tasks", "show all my open tasks",
                "what's on my task list", "whats on my task list",
            ],
            "flags": TASK_LIST_FLAGS
        },
        "search": {
            "description": "Search tasks by keyword",
            "aliases": ["/tasksearch", "/ts", "/taskfind"],
            "nl_triggers": [
                "do i have any tasks about", "find tasks related to", "do i have anything to do about",
                "search my tasks for", "any tasks related to", "look up tasks about",
            ],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["query"]
        },
        "pending": {
            "description": "Show all overdue and today's pending tasks",
            "aliases": ["/pending", "/pd", "/overdue"],
            "nl_triggers": [
                "what's pending", "whats pending", "what am i behind on", "what's overdue",
                "whats overdue", "what do i still need to do today", "show me what's due today",
                "what tasks are past their deadline", "what haven't i done yet",
            ],
            "flags": {},
        },
        "update": {
            "description": "Update a task's title, status, priority, or deadline by ID",
            "details": _TASK_PLANNING_DETAILS,
            "aliases": ["/taskupdate", "/tu", "/taskupd"],
            "flags": TASK_UPDATE_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"]
        },
        "complete": {
            "description": "Mark a task as done by ID",
            "aliases": ["/taskdone", "/td", "/done"],
            "flags": TASK_COMPLETE_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"]
        },
        "skip": {
            "description": "Won't do a task by ID: skips one cycle of a recurring one, cancels a one-off",
            "details": "Use when the user did not and will not do it; never use 'complete' for that. A skip is kept "
                       "in the history as skipped, is not counted as done and keeps the streak. --date (YYYY-MM-DD, "
                       "not in the future) picks the cycle of a recurring task.",
            "aliases": ["/taskskip", "/tskip"],
            "flags": TASK_COMPLETE_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"]
        },
        "cancel": {
            "description": "Cancel a task by ID",
            "aliases": ["/taskcancel", "/tcancel", "/tc"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"]
        },
        "snooze": {
            "description": "Snooze the no-deadline escalation reminder for a task by ID",
            "aliases": ["/tasksnooze", "/snooze"],
            "flags": TASK_SNOOZE_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"]
        },
        "delete": {
            "description": "Delete a task permanently by ID",
            "aliases": ["/taskdelete", "/trm", "/taskrm"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"]
        }
    },
    "note": {
        "add": {
            "description": "Save a new note with optional title, tags, or links",
            "aliases": ["/noteadd", "/n", "/na", "/note"],
            "flags": NOTE_ADD_FLAGS,
            "requires_args": True,
            "arg_keys": ["content"]
        },
        "search": {
            "description": "Search notes by keyword",
            "aliases": ["/notesearch", "/ns", "/notefind"],
            "nl_triggers": [
                "find my note about", "find note about", "search my notes for", "search for notes on",
                "do i have a note about", "find notes about", "find notes mentioning",
                "look for notes about", "look for notes mentioning",
            ],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["query"]
        },
        "list": {
            "description": "List all saved notes",
            "aliases": ["/notelist", "/nl", "/notes"],
            "nl_triggers": [
                "show all my notes", "show my notes", "list my notes", "list recent notes",
                "what notes do i have", "display my saved notes", "give me all my notes",
            ],
            "flags": {}
        },
        "get": {
            "description": "Get a single note by ID",
            "aliases": ["/noteget", "/ng"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"]
        },
        "update": {
            "description": "Update a note's content by ID",
            "aliases": ["/noteupdate", "/nu", "/noteupd"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"]
        },
        "delete": {
            "description": "Delete a note by ID",
            "aliases": ["/notedelete", "/nd", "/ndel", "/nrm", "/noterm"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"]
        }
    },
    "event": {
        "add": {
            "description": "Add a calendar event with title, start, and optional end time or duration",
            "details": _EVENT_PLANNING_DETAILS,
            "aliases": ["/eventadd", "/ea", "/event"],
            "flags": EVENT_ADD_FLAGS,
            "requires_args": True,
            "arg_keys": ["title"]
        },
        "list": {
            "description": "List calendar events in a date range (default: the next 14 days)",
            "details": (
                "Recurring events tagged work are left out on the user's days off (an all-day event tagged exactly 'pto') "
                "and public holidays, and those tagged school during an all-day 'school holidays' event and on public "
                "holidays; one-off events are always listed. To keep one meeting while off, add it as a one-off event. "
                "start and end are ISO datetimes (an offset such as +01:00 is allowed; a date-only end means the end of "
                "that day). Recurring events are expanded into one entry per occurrence. Datetimes in the result carry "
                "their UTC offset and the result states the display `timezone`. Each event includes its tags and "
                "notification_profile: light/aware events are droppable, important/cant_miss are not."
            ),
            "aliases": ["/eventlist", "/el", "/events"],
            "nl_triggers": [
                "what's on my calendar", "whats on my calendar", "show my schedule",
                "what events do i have", "what meetings do i have", "show my upcoming events",
                "what does my calendar look like",
            ],
            "flags": EVENT_LIST_FLAGS
        },
        "update": {
            "description": "Update a calendar event by ID",
            "details": _EVENT_PLANNING_DETAILS + " Updates apply to the whole recurring series; the per-event timezone is not editable here.",
            "aliases": ["/eventupdate", "/eu", "/eventupd", "/move"],
            "flags": EVENT_UPDATE_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"]
        },
        "skip": {
            "description": "Skip one occurrence of a recurring event (a date, YYYY-MM-DD)",
            "details": _EVENT_SKIP_DETAILS,
            "aliases": ["/eventskip", "/skip"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "date"]
        },
        "unskip": {
            "description": "Bring back a skipped occurrence of a recurring event (a date, YYYY-MM-DD)",
            "aliases": ["/eventunskip", "/unskip"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "date"]
        },
        "reschedule": {
            "description": "Move one occurrence of a recurring event to another time (the series is untouched)",
            "details": _EVENT_RESCHEDULE_DETAILS,
            "aliases": ["/eventreschedule", "/reschedule"],
            "flags": {**FLAG_START, **FLAG_END},
            "requires_args": True,
            "arg_keys": ["id", "date"]
        },
        "unreschedule": {
            "description": "Put a moved occurrence of a recurring event back at its series time (a date, YYYY-MM-DD)",
            "aliases": ["/eventunreschedule", "/unreschedule"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "date"]
        },
        "endseries": {
            "description": "End a recurring event: its last occurrence is the one before a date (YYYY-MM-DD)",
            "details": _EVENT_END_SERIES_DETAILS,
            "aliases": ["/eventend", "/endseries"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "date"]
        },
        "delete": {
            "description": "Delete a calendar event by ID",
            "details": "Deletes the whole event; for a recurring one that removes every occurrence, past ones included. To miss a single occurrence use skip, to stop the series use endseries.",
            "aliases": ["/eventdelete", "/ed", "/edel", "/eventrm", "/cancel"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"]
        }
    },
    "shopping": {
        "add": {
            "description": "Add an item to the shopping list",
            "aliases": ["/shop", "/sa", "/shopping", "/buy"],
            "details": (
                "Each thing you buy is one product (matched by name, ignoring case). A new name creates the product "
                "with the given category and unit as its defaults; an existing one reuses them, so unit and quantity "
                "can be omitted. Rejected with 409 when the product is already pending on the list."
            ),
            "flags": SHOPPING_ADD_FLAGS,
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "list": {
            "description": "List shopping items with optional filters by status, category, or priority",
            "aliases": ["/shoplist", "/sl", "/shoppinglist"],
            "nl_triggers": ["show my shopping list", "what do i need to buy", "what's on my grocery list", "whats on my grocery list"],
            "flags": SHOPPING_LIST_FLAGS,
        },
        "complete": {
            "description": "Mark a shopping item as bought",
            "aliases": ["/bought", "/shopbought", "/sb"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "delete": {
            "description": "Remove a shopping item",
            "aliases": ["/shopdelete", "/shoprm", "/sdrm"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "update": {
            "description": "Update a shopping item by ID",
            "aliases": ["/shopupdate", "/su", "/shopupd"],
            "flags": SHOPPING_UPDATE_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "wishlist": {
        "add": {
            "description": "Add an item to your wishlist",
            "aliases": ["/wish", "/wa", "/wishadd"],
            "flags": WISHLIST_ADD_FLAGS,
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "list": {
            "description": "List wishlist items",
            "aliases": ["/wishlist", "/wl"],
            "nl_triggers": ["show my wishlist", "what's on my wish list", "whats on my wish list", "list everything on my wishlist"],
            "flags": WISHLIST_LIST_FLAGS,
        },
        "delete": {
            "description": "Remove an item from the wishlist",
            "aliases": ["/wishrm", "/wd", "/wishdelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "promote": {
            "description": "Move a wishlist item to the shopping list",
            "aliases": ["/promote", "/wp", "/wishpromote"],
            "flags": {**FLAG_PRIORITY},
            "requires_args": True,
            "arg_keys": ["name"],
        },
    },
    "language": {
        "practice": {
            "description": "Start a shadowing/pronunciation session "
            "(language_code defaults to English). Pass comma-separated words/phrases instead "
            "of a count to force-practice those chunks; optionally add level:<CEFR> to steer "
            "a newly created chunk's difficulty",
            # /practice is a legacy alias for /shadow; kept for one release.
            "aliases": ["/shadow", "/practice", "/pr"],
            "flags": {"--level": "level", "-l": "level"},
            "arg_keys": ["language_code", "count"],
        },
        "review": {
            "description": "Start an SRS review session "
            "(language_code defaults to English). Pass comma-separated words/phrases instead "
            "of a count to force-practice those chunks; optionally add level:<CEFR> to steer "
            "a newly created chunk's difficulty",
            "aliases": ["/review", "/rv"],
            "flags": {"--level": "level", "-l": "level"},
            "arg_keys": ["language_code", "count"],
        },
        "produce": {
            "description": "Start a production practice session for a language "
            "(sentence, translate, journal, timed writing, or spoken speak/retell; "
            "language_code defaults to English if omitted; level:<CEFR> steers a generated "
            "retell passage's difficulty)",
            "aliases": ["/produce", "/prod"],
            "flags": {"--level": "level", "-l": "level"},
            "arg_keys": ["language_code", "task_type", "count"],
        },
        "conversation": {
            "description": "Start a free-form spoken conversation session "
            "(language_code defaults to English). Add 'roleplay <scenario>' for a scripted "
            "roleplay instead. level:<CEFR> (e.g. level:a0 for total beginner) sets the "
            "session's difficulty",
            "aliases": ["/conversation", "/talk"],
            "flags": {"--level": "level", "-l": "level"},
            "arg_keys": ["language_code", "rest"],
        },
        # Convenience alias: /roleplay <lang> <scenario> is equivalent to
        # /conversation <lang> roleplay <scenario>. Both resolve to action="conversation".
        "conversation_roleplay": {
            "description": "Start a roleplay conversation practice session for a language "
            "(language_code defaults to English if omitted; level:<CEFR> (e.g. level:a0 for a "
            "total-beginner register) steers the whole session's difficulty)",
            "action": "conversation",
            "aliases": ["/roleplay"],
            "flags": {"--level": "level", "-l": "level"},
            "arg_keys": ["language_code", "rest"],
            "implicit_flags": {"mode": "roleplay"},
        },
        "stop": {
            "description": "Stop the active language practice, review, production, or conversation session",
            "aliases": ["/stop", "/stop-practice", "/stop-review", "/stop-conversation"],
            "flags": {},
        },
    },
    "cs": {
        "context": {
            "description": "Load your CS practice weak spots (weakest tags, streak, untried tags) "
            "into chat context for the next few hours",
            "aliases": ["/csmentor", "/cscontext", "/csstudy"],
            "flags": {},
        }
    },
    "study": {
        "plans": {
            "description": "List your active and backlog study plans with their open items",
            "aliases": ["/studyplans", "/study"],
            "flags": {},
        },
        "today": {
            "description": "Today's practice session (due items by track deficit, within the daily cap) with review-due and idle tracks",
            "details": "Fixed rules, no LLM: shorter on busy days or while overloaded, empty on rest days and during a pause.",
            "aliases": ["/studytoday", "/stoday"],
            "flags": {},
        },
        "budget": {
            "description": "This week's study minutes: budget, logged and committed, per track",
            "aliases": ["/studybudget"],
            "flags": {},
        },
        "log": {
            "description": "Log a practice session of an item (id or part of its name): minutes, value (BPM, %...), rating again/hard/good/easy, note",
            "details": "Minutes default to the item's. Rating drives maintenance spacing (good if omitted). done_at is an ISO local time (never in the future).",
            "aliases": ["/plog", "/practicelog"],
            "flags": {
                "--minutes": "minutes", "--value": "value", "--rating": "rating", "--note": "note", "--at": "done_at",
            },
            "requires_args": True,
            "arg_keys": ["item", "rest"],
        },
        "skip": {
            "description": "Skip a practice item until tomorrow (no log, no penalty)",
            "aliases": ["/pskip"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["item"],
        },
        "item_add": {
            "description": "Add a practice item to a plan: plan id, then the description. --kind one_shot|drill|maintenance, --minutes, --cadence (drills)",
            "details": "kind: one_shot (done at its first log), drill (needs --cadence, an RRULE such as FREQ=DAILY or FREQ=WEEKLY;BYDAY=MO,WE,FR) or maintenance (spaced forever). Optional: --objective text, --target number with --comparator >= or <= and --target-unit (bpm, %, min, grade, count), --role warmup|exercise|application, --path-unit (a unit id of the same plan; omit for a path-wide item), --url, --material, --reason.",
            "aliases": ["/itemadd"],
            "flags": {
                "--kind": "kind", "--minutes": "minutes", "--cadence": "cadence", "--objective": "objective",
                "--target": "target", "--comparator": "comparator", "--unit": "target_unit",
                "--target-unit": "target_unit", "--role": "role", "--path-unit": "unit",
                "--url": "url", "--material": "material", "--reason": "reason",
            },
            "requires_args": True,
            "arg_keys": ["plan", "description"],
        },
        "item_update": {
            "description": "Change a practice item (id or part of its name): minutes, cadence, objective, target, description, url...",
            "details": "--path-unit moves the item to another unit of its plan (a unit id), or none to make it path-wide.",
            "aliases": ["/itemedit"],
            "flags": {
                "--description": "description", "--minutes": "minutes", "--cadence": "cadence",
                "--objective": "objective", "--target": "target", "--comparator": "comparator",
                "--unit": "target_unit", "--target-unit": "target_unit", "--role": "role", "--path-unit": "unit",
                "--url": "url", "--material": "material", "--reason": "reason",
            },
            "requires_args": True,
            "arg_keys": ["item"],
        },
        "item_reached": {
            "description": "Mark a drill's objective as reached: it moves to spaced maintenance",
            "aliases": ["/itemreached"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["item"],
        },
        "item_retire": {
            "description": "Retire a practice item for good",
            "aliases": ["/itemretire"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["item"],
        },
        "plan_add": {
            "description": "Create a study plan: title, --track (id or name), --goal, --priority low|medium|high, --tags",
            "details": "The plan goes live when its weekly cost fits its track's share, otherwise it waits in the backlog (the reply says why).",
            "aliases": ["/studyplanadd"],
            "flags": {"--track": "track", "--goal": "goal", **FLAG_PRIORITY, **FLAG_TAGS},
            "requires_args": True,
            "arg_keys": ["title"],
        },
        "plan_update": {
            "description": "Change a study plan (id): --title, --goal, --priority low|medium|high, --tags (replaces them)",
            "aliases": ["/studyplanedit"],
            "flags": {"--title": "title", "--goal": "goal", **FLAG_PRIORITY, **FLAG_TAGS},
            "requires_args": True,
            "arg_keys": ["plan"],
        },
        "plan_action": {
            "description": "Activate, complete or abandon a study plan: plan id, then activate|complete|abandon",
            "aliases": ["/studyplan"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["plan", "verb"],
        },
        "tracks": {
            "description": "List study tracks with their weekly share, pause, review due and skill levels",
            "aliases": ["/studytracks"],
            "flags": {},
        },
        "track_update": {
            "description": "Change a track (id or name): --minutes weekly share (or none), --pause-until YYYY-MM-DD (or none), --review-days, --scale",
            "details": "scale is the level scale: cefr, grade or rating.",
            "aliases": ["/trackedit"],
            "flags": {
                "--minutes": "minutes", "--pause-until": "pause_until", "--review-days": "review_days",
                "--scale": "scale",
            },
            "requires_args": True,
            "arg_keys": ["track"],
        },
        "skill_set": {
            "description": "Set a track's skill level: track, --skill name, --level, --note evidence",
            "aliases": ["/skillset"],
            "flags": {"--skill": "skill", "--level": "level", "--note": "note"},
            "requires_args": True,
            "arg_keys": ["track"],
        },
        "review_add": {
            "description": "Record what a review of a track decided and why: track, then the note",
            "aliases": ["/studyreview"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["track", "note"],
        },
        "track_add": {
            "description": "Create a study track: name, --minutes weekly share, --review-days review cadence, --scale cefr|grade|rating, --description",
            "details": "Without --minutes the track gets an even split of the weekly budget. --review-days defaults to 7.",
            "aliases": ["/trackadd"],
            "flags": {
                "--description": "description", "--minutes": "minutes", "--review-days": "review_days",
                "--scale": "scale",
            },
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "path_add": {
            "description": "Create a path (a plan of ordered units) from JSON: track, title, goal, units with their items, path-wide items",
            "details": _STUDY_PATH_DETAILS,
            "aliases": ["/pathadd"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["path"],
        },
        "units": {
            "description": "List a path's units (plan id) with their status, objective and items",
            "aliases": ["/units"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["plan"],
        },
        "unit_add": {
            "description": "Insert a unit into a path: plan id, then the unit as JSON (title, objective, concept, material, position, items)",
            "details": "unit is a JSON object: {\"title\", \"objective\", \"concept\" (markdown), \"material\" (markdown), \"position\" (0-based index in the unit order, only after the current unit; omit for the end), \"items\": [item objects as in path_add]}. It starts locked; in an active path with no current unit it becomes current.",
            "aliases": ["/unitadd"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["plan", "unit"],
        },
        "unit_update": {
            "description": "Change a unit (id): --title, --concept, --material, --objective",
            "aliases": ["/unitedit"],
            "flags": {"--title": "title", "--concept": "concept", "--material": "material", "--objective": "objective"},
            "requires_args": True,
            "arg_keys": ["unit"],
        },
        "unit_reached": {
            "description": "Mark a path's current unit (id) as reached: the next unit unlocks and its unreached drills move to maintenance",
            "aliases": ["/unitreached"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["unit"],
        },
        "unit_reorder": {
            "description": "Reorder a path's locked units: plan id, then every locked unit id in the new order (comma-separated)",
            "details": "Locked units always stay after the current and done ones.",
            "aliases": ["/unitorder"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["plan", "units"],
        },
        "unit_delete": {
            "description": "Delete a locked unit (id) and its items; refused when any of its items was logged",
            "aliases": ["/unitdelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["unit"],
        },
        "progress": {
            "description": "Practice per item of a track since a date (default: its last review): sessions, minutes, first and last logged value vs target",
            "details": "since is YYYY-MM-DD; without it, the date of the track's last review note (or 14 days ago). Values are what the logs carry (BPM, speed %).",
            "aliases": ["/studyprogress"],
            "flags": {"--since": "since"},
            "requires_args": True,
            "arg_keys": ["track"],
        },
        "theory": {
            "description": "Preview a theory spec (scale, arpeggio, arpeggio-progression, chromatic): a plain tab, bar count and alphaTex",
            "details": _THEORY_SPEC_DETAILS,
            "aliases": ["/theory"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["spec"],
        },
        "reviews": {
            "description": "Show the latest review notes of a track",
            "aliases": ["/studyreviews"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["track"],
        },
    },
    "recall": {
        "search": {
            "description": "Search memories, notes, tasks and travel notes by meaning",
            "details": (
                "It does not search structured records: for an address or opening hours use place, for a birthday or "
                "phone number contact, for money finance, for trips and bookings travel_trip. When nothing comes back, "
                "check the matching one before saying it is unknown."
            ),
            "aliases": ["/recall", "/rc", "/remember"],
            "nl_triggers": [
                "what did i say about", "do i have anything about", "do i have anything saved about",
                "what do i know about", "recall what i said about", "recall what i wrote about",
                "find anything i have about", "pull up what i know about", "what have i said about",
            ],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["query"],
        }
    },
    "weather": {
        "current": {
            "description": "Get current weather for a location",
            "aliases": ["/weather", "/wx"],
            "nl_triggers": ["what's the weather", "whats the weather", "how is the weather", "what's the forecast", "whats the forecast"],
            "flags": {"-d": "date", "--date": "date"},
            "arg_keys": ["location"]
        }
    },
    "assistant": {
        "focus": {
            "description": "Get a recommendation on what to focus on right now",
            "aliases": ["/focus", "/next", "/whatnow"],
            "nl_triggers": [
                "what should i work on", "what's my next focus", "whats my next focus",
                "what should i tackle next", "give me a focus suggestion",
            ],
            "flags": {},
        },
        "intent_test": {
            "description": "Score a phrase against every intent example to see how natural-language routing would treat it",
            "aliases": ["/intenttest"],
            "details": (
                "Read-only: no LLM call, nothing executed or saved. Scores are cosine similarity (0 to 1) of the phrase "
                "against every example in intent_examples.py, the same match Telegram uses. The result has `outcome` "
                "(command: top score >= threshold, runs that intent; shortlist: between floor and threshold, an LLM picks "
                "among the top intents; no_command: below the floor, falls to chat), the current `threshold` and "
                "`shortlist_floor`, `matches` (the top --limit examples, default 10, with rank), and `by_intent` (best "
                "example of every intent with its rank in the full ranking, so a near miss shows). --expect <intent> adds "
                "`expected` with that intent's best score, rank and gap to the winner. Workflow: test the phrase, add "
                "examples for the expected intent to intent_examples.py, redeploy, test again. One phrase per call."
            ),
            "flags": {**FLAG_LIMIT, "--expect": "expect"},
            "requires_args": True,
            "arg_keys": ["text"],
        },
    },
    "reminder": {
        "set": {
            "description": "Set a reminder with a title and due time",
            "aliases": ["/remind", "/remindme"],
            "flags": {**FLAG_DUE},
            "requires_args": True,
            "arg_keys": ["title"]
        }
    },
    "pause": {
        "start": {
            "description": "Pause all reminders and briefings, and stop task urgency from escalating",
            "aliases": ["/pause", "/breath"],
            "flags": {},
            "requires_args": False,
            "arg_keys": []
        },
        "stop": {
            "description": "Resume reminders; restores escalated task urgency and shifts overdue deadlines forward",
            "aliases": ["/resume", "/unpause"],
            "flags": {},
            "requires_args": False,
            "arg_keys": []
        }
    },
    "catchup": {
        "show": {
            "description": "Suggest how to dig out of an overdue backlog: today's top tasks, spreading, dropping stale tasks",
            "aliases": ["/catchup"],
            "flags": {},
            "requires_args": False,
            "arg_keys": []
        },
        "apply": {
            "description": "Apply a catch-up suggestion: spread (re-date overdue tasks) or drop <ids> (cancel stale tasks)",
            "aliases": ["/catchupapply"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["kind", "ids"]
        }
    },
    "help": {
        "help": {
            "description": "Show available commands, or details about a specific command",
            "aliases": ["/help", "/h", "/?"],
            "flags": {},
            "requires_args": False,
            "arg_keys": ["query"]
        }
    },
    "finance": {
        # --- Transactions ---
        "transaction_add": {
            "description": "Log a financial transaction with amount, category, and merchant",
            "aliases": ["/transactionadd", "/tra", "/transaction"],
            "flags": TXN_ADD_FLAGS,
            "requires_args": False,
            "arg_keys": ["description"]
        },
        # Convenience aliases that pre-set transaction type via implicit_flags.
        # Both resolve to action="transaction_add" at the service layer.
        "transaction_add_expense": {
            "description": "Log an expense quickly",
            "action": "transaction_add",
            "aliases": ["/expense", "/exp"],
            "flags": TXN_ADD_FLAGS,
            "requires_args": False,
            "arg_keys": ["description"],
            "implicit_flags": {"type": "expense"}
        },
        "transaction_add_income": {
            "description": "Log income quickly",
            "action": "transaction_add",
            "aliases": ["/income", "/inc"],
            "flags": TXN_ADD_FLAGS,
            "requires_args": False,
            "arg_keys": ["description"],
            "implicit_flags": {"type": "income"}
        },
        "transaction_list": {
            "description": "List transactions with optional filters by category, merchant, type, period, amount or text",
            "details": "--currency is a code (PLN, EUR). --tags is a comma-separated list combined per --tags-mode: "
                       "all (default, every tag), any (at least one) or none (none of them). Each result carries its tags. "
                       "--amount finds one exact amount, --min-amount/--max-amount a range; the sign is ignored and the "
                       "amount is read in --currency, or in EUR when no currency is given. --search matches the description, "
                       "merchant or the bank's raw text (where an imported charge's merchant and town are).",
            "aliases": ["/transactionlist", "/trl", "/transactions"],
            "flags": TXN_LIST_FLAGS
        },
        "transaction_update": {
            "description": "Update a transaction by ID",
            "aliases": ["/transactionupdate", "/tru", "/transactionupd"],
            "flags": TXN_UPDATE_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"]
        },
        "transaction_tag": {
            "description": "Add or remove tags on transactions: comma-separated ids, then --add and/or --remove comma-separated tags",
            "details": "Only the named tags change; a transaction's other tags stay. Check the charges first with transaction_list "
                       "(--currency, --tags): for a trip, tag only charges in the trip's own currency. Returns each "
                       "transaction's tags after the change; unknown ids are a 404 and nothing changes.",
            "aliases": ["/transactiontag", "/trt"],
            "flags": TXN_TAG_FLAGS,
            "requires_args": True,
            "arg_keys": ["ids"]
        },
        "transaction_delete": {
            "description": "Delete a transaction by ID",
            "aliases": ["/transactiondelete", "/trd", "/transactionrm"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"]
        },
        # --- Budgets ---
        "budget_set": {
            "description": "Set or clear the monthly spending target for a category (omit amount to clear)",
            "aliases": ["/budgetset", "/bs", "/budget"],
            "flags": BUDGET_SET_FLAGS,
            "requires_args": True,
            "arg_keys": ["category", "amount"]
        },
        # --- Spending analytics ---
        # First positional arg is the period ("this month", "last week", "this year", etc.)
        # Falls back to current month at the service layer when omitted.
        "spending_report": {
            "description": "Get a spending breakdown report for a period",
            "aliases": ["/spendingreport", "/sr", "/spent", "/spending"],
            "flags": SPENDING_REPORT_FLAGS,
            "arg_keys": ["period"]
        },
        "spending_average": {
            "description": "Get average spending per period",
            "aliases": ["/spendingaverage", "/sav", "/avgspend"],
            "flags": SPENDING_AVERAGE_FLAGS,
            "arg_keys": ["period"]
        },
        "spending_top": {
            "description": "Get top spending categories for a period",
            "aliases": ["/spendingtop", "/stp", "/topspend", "/top5"],
            "flags": SPENDING_TOP_FLAGS,
            "arg_keys": ["period"]
        },
        "spending_tags": {
            "description": "Top spending tags for a period and which tags go together on the same expenses",
            "details": "Period defaults to this month (or --from/--to YYYY-MM-DD, or 'all time'); --top (default 5) caps "
                       "both lists. An expense with several tags counts under each, so share_pct can add up past 100. "
                       "Each pair puts the tag on more expenses first: b_with_a_pct 100 means tag_b never appears "
                       "without tag_a; overlap_pct is the Jaccard overlap; lift above 1 means they meet more often "
                       "than chance. --tags (comma-separated, --tags-mode all|any) scopes both lists to those "
                       "expenses, e.g. --tags travel shows the tags found on travel spend.",
            "aliases": ["/spendingtags", "/stg", "/toptags", "/tagspend"],
            "flags": SPENDING_TAGS_FLAGS,
            "arg_keys": ["period"]
        },
        # --- Trends (read-only, for the financial advisor) ---
        "net_worth": {
            "aliases": ["/networth", "/nw"],
            "description": "Net worth history: the running total of all accounts per month (or day)",
            "details": "--from/--to YYYY-MM-DD trim the buckets (the running total always counts the full history up to "
                       "--to, default today); --group-by month (default) or day; --currency (default EUR). Read-only.",
            "flags": {**FLAG_FROM_DATE, **FLAG_TO_DATE, **FLAG_CURRENCY, **FLAG_GROUP_BY},
        },
        "spending_over_time": {
            "aliases": ["/spendingovertime", "/sot"],
            "description": "Expense totals per month (or day) over a period, optionally for one category or account",
            "details": "Period defaults to this month, so pass --period 'this year' or --from/--to for a trend. "
                       "--group-by month (default) or day; --currency (default EUR). Transfers are not spending. Read-only.",
            "flags": SERIES_FLAGS,
            "arg_keys": ["period"],
        },
        "income_vs_expense": {
            "aliases": ["/incomevsexpense", "/ive"],
            "description": "Income and expenses side by side per month (or day): the surplus or deficit trend",
            "details": "Period defaults to this month, so pass --period 'this year' or --from/--to for a trend. "
                       "--group-by month (default) or day; --currency (default EUR); --category/--account narrow it. Read-only.",
            "flags": SERIES_FLAGS,
            "arg_keys": ["period"],
        },
        "spending_by_account": {
            "aliases": ["/spendingbyaccount", "/sba"],
            "description": "Expense totals per account for a period",
            "flags": SERIES_FLAGS,
            "arg_keys": ["period"],
        },
        "income_report": {
            "aliases": ["/incomereport", "/ir"],
            "description": "Income breakdown by category for a period",
            "flags": SERIES_FLAGS,
            "arg_keys": ["period"],
        },
        "coverage": {
            "aliases": ["/coverage", "/cov"],
            "description": "Transactions per month (or day): shows months with missing imports before trusting a trend",
            "details": "A month with far fewer transactions than its neighbours usually means a missing statement import. "
                       "--account narrows to one account; --from/--to YYYY-MM-DD; --group-by month (default) or day.",
            "flags": {**FLAG_ACCOUNT, **FLAG_FROM_DATE, **FLAG_TO_DATE, **FLAG_GROUP_BY},
        },
        "budget_history": {
            "aliases": ["/budgethistory", "/bh"],
            "description": "Budget vs spent per category for the last N finance cycles (default 6, max 24)",
            "details": "--cycles N. Each cycle lists categories (and tags) with limit and spent. Read-only.",
            "flags": {"--cycles": "cycles"},
            "arg_keys": ["cycles"],
        },
        "budget_averages": {
            "aliases": ["/budgetaverages", "/bav"],
            "description": "Average monthly spend per category over the last N months (default 12, max 12)",
            "details": "--months N. Use it as the baseline when proposing budget targets. Read-only.",
            "flags": {"--months": "months"},
            "arg_keys": ["months"],
        },
        "installments": {
            "aliases": ["/installments", "/inst"],
            "description": "Installment plans (default open): installments paid, remaining, interest paid so far",
            "details": "--status open (default) or closed; --account narrows to one account. remaining_amount_estimate "
                       "splits the original amount evenly, so treat it as an estimate. Read-only.",
            "flags": {**FLAG_STATUS, **FLAG_ACCOUNT},
        },
        # --- Financial advisor (read first, write only after the user agrees) ---
        "cash_flow": {
            "aliases": ["/cashflow"],
            "description": "Per month: income, expenses (committed vs variable), surplus, plus the next 6 months of committed outgoings",
            "details": "--months N (default 6, max 12) complete months. Transfers and trip-tagged spend are not expenses; "
                       "accounts in the planning exclusion setting are ignored. Committed = installment plans, recurring "
                       "expense rules and loan payments. Read confidence and notes before trusting the numbers. Read-only.",
            "flags": {"--months": "months"},
            "arg_keys": ["months"],
        },
        "emergency_fund": {
            "aliases": ["/emergencyfund"],
            "description": "Emergency fund: counted balance, target, months covered, gap and the stages (1, 3, final months)",
            "details": "Uses the planning settings (months, fixed target, counted and ignored accounts); typical expenses are the "
                       "median of the last 12 complete months. next_stage_* is the next target to work toward. Read-only.",
            "flags": {},
        },
        "projection": {
            "aliases": ["/projection"],
            "description": "When each target is reached (buffer stages, loans, goals) in the plan, current and cautious scenarios, with what-ifs",
            "details": "Month by month for up to 10 years with inflation and income growth from the planning settings. "
                       "Scenarios: plan (each goal's planned amount), current (no plans, surplus down the ladder), cautious "
                       "(lower income, higher spend, more inflation). Report the range, never one date. What-ifs: --extra-monthly N "
                       "(negative = more spending), --one-off AMOUNT [--one-off-in MONTHS] (a purchase), --prepay AMOUNT --prepay-loan ID, "
                       "--months N (12-120), --series true (monthly balances). Savings interest and investment returns are not modelled. Read-only.",
            "flags": {
                "--extra-monthly": "extra_monthly", "--one-off": "one_off", "--one-off-in": "one_off_in",
                "--prepay": "prepay", "--prepay-loan": "prepay_loan", "--months": "months", "--series": "series",
            },
        },
        "upcoming": {
            "aliases": ["/upcomingexpenses"],
            "description": "Known spending ahead: planned trips (priced from past trips) and birthdays, by month",
            "details": "--months N (1-12, default 6). Trips are priced at the typical daily cost of past trips times their days, minus "
                       "what is already charged; no past trip spend means no price. Birthdays carry no amount. Each item says how "
                       "it was priced (basis). Add priced totals to the forecast; never present an estimate as a fact. Read-only.",
            "flags": {"--months": "months"},
            "arg_keys": ["months"],
        },
        "wishlist_affordability": {
            "aliases": ["/wishlistaffordability"],
            "description": "Each priced wishlist item bought now: fits, or which goals and loans it delays and by how many months",
            "details": "Runs the plan scenario once per item with its price as a one-off today and compares every milestone with the "
                       "base run. Items are judged alone, not as a basket. Unpriced items are listed as unpriced. Read-only.",
            "flags": {},
        },
        "health": {
            "aliases": ["/financehealth"],
            "description": "Financial checkup now: score 0-100 with its parts, warnings (critical first), tips and the figures behind them",
            "details": "Computed from cash flow, the emergency fund, budgets, goals, loans and net worth; nothing is stored. "
                       "Open any advice with the critical warnings. Read confidence and notes first: low confidence means "
                       "missing months or little history. Tips are opportunities sized with the user's own numbers. Read-only.",
            "flags": {},
        },
        "health_snapshot": {
            "aliases": ["/healthsnapshot"],
            "description": "Store the current checkup as a snapshot (score, warnings, tips) with optional notes on what was suggested",
            "details": "--notes TEXT (what you suggested; the next checkup reads it). Only after the user confirms a checkup. Writes one row.",
            "flags": {"--notes": "notes"},
            "arg_keys": ["notes"],
        },
        "health_history": {
            "aliases": ["/healthhistory"],
            "description": "Past checkup snapshots, newest first: score, warnings, tips and the notes left then",
            "details": "--limit N (default 12, max 100). Compare with the current health to say what changed since last time. Read-only.",
            "flags": {"--limit": "limit"},
            "arg_keys": ["limit"],
        },
        "loan_add": {
            "aliases": ["/loanadd"],
            "description": "Add a loan: name, principal, annual rate %, start date, term in months, monthly payment",
            "details": "--name --principal --rate (annual %, as the contract says) --start YYYY-MM-DD --term MONTHS --payment AMOUNT. "
                       "Optional: --lender --apr --fee (early-repayment fee as % of the amount prepaid; omit when unknown) --notes, "
                       "a lender-statement anchor --balance-left AMOUNT --balance-as-of YYYY-MM-DD (both together; the balance then "
                       "matches the statement), and how its payments are recognised: --recurring-id (a recurring rule), "
                       "--payment-category-id or --payment-merchant (text found in the merchant or description). "
                       "Balance, interest and payoff are computed, never stored.",
            "flags": FLAG_LOAN,
        },
        "loan_list": {
            "aliases": ["/loans"],
            "description": "List loans with balance left, next payment, payoff date and interest remaining (default active)",
            "details": "--status active (default) or closed. Read-only.",
            "flags": FLAG_STATUS,
        },
        "loan_update": {
            "aliases": ["/loanupdate"],
            "description": "Update a loan by ID (any loan_add field, plus --status active|closed); an empty value clears a field",
            "details": "Update the statement anchor (--balance-left with --balance-as-of) whenever the user gives a newer lender statement.",
            "flags": {**FLAG_LOAN, "--status": "status"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "loan_projection": {
            "aliases": ["/loanprojection"],
            "description": "One loan with its computed schedule figures; --extra / --lump add a prepayment what-if",
            "details": "--extra AMOUNT paid on top of every installment, --lump AMOUNT paid once today. Reports months and interest "
                       "saved; when the loan's early-repayment fee is unknown the net saving is null: say so, never guess a fee.",
            "flags": {"--extra": "extra_monthly", "--lump": "lump"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "goal_add": {
            "aliases": ["/goaladd"],
            "description": "Add a goal: kind buffer (emergency fund), pay_off (needs --loan-id) or save (needs --account-id and --target)",
            "details": "--name --kind buffer|pay_off|save; optional --target AMOUNT, --target-date YYYY-MM-DD, --account-id, --loan-id, "
                       "--priority (lower first, default 100), --notes. Progress is derived from balances; a buffer goal reads the "
                       "emergency fund. Create goals only after the user agrees to the plan.",
            "flags": FLAG_GOAL,
        },
        "goal_list": {
            "aliases": ["/goals"],
            "description": "List goals with progress, active plan, projected date and on-track (default active)",
            "details": "--status active (default), achieved, archived or all. Read-only.",
            "flags": FLAG_STATUS,
        },
        "goal_update": {
            "aliases": ["/goalupdate"],
            "description": "Update a goal by ID (name, target, target date, account, loan, priority, notes, --status)",
            "flags": FLAG_GOAL,
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "goal_plan_set": {
            "aliases": ["/goalplanset"],
            "description": "Set a goal's plan: the monthly contribution (the previous plan is kept as history)",
            "details": "--monthly AMOUNT (extra to a loan for pay_off goals), --assumptions TEXT (what the plan assumes). "
                       "Only after the user agrees to the plan.",
            "flags": {"--monthly": "monthly_contribution", "--assumptions": "assumptions"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "goal_plan_get": {
            "aliases": ["/goalplan"],
            "description": "A goal's plans, the active one first, then the history",
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        # --- Balance ---
        "budget_status": {
            "description": "Check spending vs. target per category for a month",
            "aliases": ["/budgetstatus", "/bst", "/budgetlist", "/bl", "/budgets", "/budgetremaining", "/br", "/remaining", "/left"],
            "flags": BUDGET_STATUS_FLAGS,
            "arg_keys": ["period"]
        },
        "balance_forecast": {
            "description": "Forecast your balance for a future period",
            "aliases": ["/balanceforecast", "/bfc", "/forecast", "/predict"],
            "flags": BALANCE_FORECAST_FLAGS,
            "arg_keys": ["period"]
        }
    },
    "account": {
        "list": {
            "description": "List finance accounts, optionally filtered by type, currency, or active status",
            "aliases": ["/accountlist", "/accounts"],
            "flags": {"--type": "type", "--currency": "currency", "--active": "is_active"},
        },
        "get": {
            "description": "Get a single finance account by ID",
            "aliases": ["/accountget"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "category": {
        "list": {
            "description": "List all finance categories",
            "aliases": ["/categorylist", "/categories"],
            "flags": {},
        },
    },
    "recurring": {
        "list": {
            "description": "List recurring transaction rules, optionally filtered by account, type, or active status",
            "aliases": ["/recurringlist", "/recurring"],
            "flags": {"--active": "active", "--type": "type", "--account_id": "account_id"},
        },
        "get": {
            "description": "Get a single recurring transaction rule by ID",
            "aliases": ["/recurringget"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "contact": {
        "list": {
            "description": "List contacts, optionally filtered by relationship (family, relative, close_friend, friend, kid, other)",
            "aliases": ["/contactlist", "/contacts"],
            "flags": {"--relationship": "relationship"},
        },
        "list_friends": {
            "description": "List your friends with their phones",
            "action": "list",
            "aliases": ["/friends"],
            "flags": {},
            "implicit_flags": {"relationship": "friend"},
        },
        "list_close_friends": {
            "description": "List your close friends with their phones",
            "action": "list",
            "aliases": ["/closefriends"],
            "flags": {},
            "implicit_flags": {"relationship": "close_friend"},
        },
        "list_kids": {
            "description": "List the kids in your contacts",
            "action": "list",
            "aliases": ["/kids"],
            "flags": {},
            "implicit_flags": {"relationship": "kid"},
        },
        "list_family": {
            "description": "List your family with their phones",
            "action": "list",
            "aliases": ["/family"],
            "flags": {},
            "implicit_flags": {"relationship": "family"},
        },
        "list_relatives": {
            "description": "List your relatives with their phones",
            "action": "list",
            "aliases": ["/relatives"],
            "flags": {},
            "implicit_flags": {"relationship": "relative"},
        },
        "search": {
            "description": "Find a contact's phone and birthday by name",
            "details": "Latin and Cyrillic spellings match each other, accents are ignored.",
            "aliases": ["/contactsearch"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["query"],
        },
        "birthday": {
            "description": "When is a contact's birthday",
            "details": "Latin and Cyrillic spellings match each other. Several matches are all returned.",
            "aliases": ["/birthday"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["query"],
        },
        "birthdays": {
            "description": "Who has a birthday today, tomorrow, this week or month",
            "details": "period: today, tomorrow, week (default, 7 days) or month (30 days). relationship: family, relative, close_friend, friend, kid or other.",
            "aliases": ["/birthdays"],
            "flags": {"--period": "period", "--relationship": "relationship"},
            "arg_keys": ["period"],
        },
        "get": {
            "description": "Get a single contact by ID",
            "aliases": ["/contactget"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "watcher": {
        "list": {
            "description": "List configured monitoring watchers",
            "aliases": ["/watcherlist", "/watchers"],
            "flags": {},
        },
        "get": {
            "description": "Get a single monitoring watcher by ID",
            "aliases": ["/watcherget"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "alert": {
        "list": {
            "description": "List monitoring alerts, optionally filtered by status (pending, done) or watcher ID",
            "aliases": ["/alertlist", "/alerts"],
            "flags": {"--status": "status", "--config_id": "config_id"},
        },
    },
    "interview": {
        "list": {
            "description": "List interview processes, optionally filtered by company or status",
            "aliases": ["/interviewlist", "/interviews"],
            "flags": {"--company_id": "company_id", "--status": "status"},
        },
        "get": {
            "description": "Get a single interview process by ID",
            "aliases": ["/interviewget"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "memory": {
        "list": {
            "description": "List stored facts about the user, optionally filtered by category (fact, preference, relationship, skill, episodic, goal) or topic",
            "details": "Only active memories unless active=false, which lists the forgotten ones.",
            "aliases": ["/memorylist", "/memories"],
            "flags": {"--category": "category", "--topic": "topic", "--active": "active"},
        },
        "search": {
            "description": "Search stored memories by keyword, or by meaning with semantic=true",
            "details": "Narrow with category or topic. semantic=true ranks by similarity: use it for a question or a theme rather than an exact word.",
            "aliases": ["/memorysearch"],
            "flags": {"--category": "category", "--topic": "topic", "--semantic": "semantic"},
            "requires_args": True,
            "arg_keys": ["query"],
        },
        "add": {
            "description": "Save a lasting fact about the user as a memory; a near-duplicate is reinforced instead",
            "details": _MEMORY_ADD_DETAILS,
            "aliases": ["/memoryadd"],
            "flags": {
                "--topic": "topic", "--importance": "importance",
                "--expires_at": "expires_at", "--expires_days": "expires_days",
            },
            "requires_args": True,
            "arg_keys": ["category", "content"],
        },
        "update": {
            "description": "Change a memory's content, topic, importance, expiry or active state",
            "details": "Only the fields given change. An empty topic clears it; expires_at=none clears the expiry. " + _MEMORY_EXPIRY_DETAILS,
            "aliases": ["/memoryupdate"],
            "flags": {
                "--content": "content", "--topic": "topic", "--importance": "importance",
                "--expires_at": "expires_at", "--expires_days": "expires_days", "--active": "active",
            },
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "forget": {
            "description": "Forget a memory: it is deactivated, not deleted",
            "details": "Undo with update active=true.",
            "aliases": ["/memoryforget"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "focus": {
        "set": {
            "description": "Set what the user is focused on for now; it goes into every chat reply until it expires",
            "details": _FOCUS_SET_DETAILS,
            "aliases": ["/focusset"],
            "flags": {"--expires_at": "expires_at", "--expires_days": "expires_days"},
            "requires_args": True,
            "arg_keys": ["name", "content"],
        },
        "list": {
            "description": "List the user's current focus items",
            "details": "Read it before planning or advising. For a recommendation of what to do next, use assistant focus.",
            "aliases": ["/focuslist"],
            "flags": {},
        },
        "clear": {
            "description": "Clear a focus item by name before it expires",
            "aliases": ["/focusclear"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["name"],
        },
    },
    "working_memory": {
        "list": {
            "description": "List active working-memory context items, optionally filtered by key substring",
            "details": "Read-only: other features keep their own state here. To record what the user is focused on, use the focus command.",
            "aliases": ["/workingmemorylist", "/wmlist"],
            "flags": {"--query": "query", "--expired": "expired"},
        },
    },
    "track": {
        "list": {
            "description": "List language tracks",
            "aliases": ["/tracklist", "/tracks"],
            "flags": {"--active_only": "active_only", "--exclude_paused": "exclude_paused"},
        },
    },
    "grammar_scope": {
        "list": {
            "description": "List a language track's grammar curriculum scope, optionally filtered by status",
            "aliases": ["/grammarscope", "/grammarscopelist"],
            "flags": {"--status": "status"},
            "requires_args": True,
            "arg_keys": ["track_id"],
        },
    },
    "briefing": {
        "history": {
            "description": "List past morning/evening briefings, optionally filtered by type",
            "aliases": ["/briefinghistory"],
            "flags": {"--type": "type", "--limit": "limit"},
        },
    },
    "interview_story": {
        "add": {
            "description": "Add a STAR interview story as 'situation | task | action | result', with optional strength (1-5) and comma-separated tags",
            "aliases": ["/storyadd", "/story"],
            "nl_triggers": [
                "add a story", "save a story", "new story:", "story:",
            ],
            "flags": {"--strength": "strength", **FLAG_TAGS},
            "requires_args": True,
            "arg_keys": ["text"],
        },
        "list": {
            "description": "List interview stories, optionally filtered by tag",
            "aliases": ["/storylist", "/stories"],
            "nl_triggers": ["list my stories", "show my stories", "show all my interview stories"],
            "flags": {"--tag": "tag", **FLAG_LIMIT, "--offset": "offset"},
        },
        "search": {
            "description": "Search interview stories by keyword",
            "aliases": ["/storysearch"],
            "nl_triggers": ["find stories about", "find my stories about"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["query"],
        },
        "tag": {
            "description": "Add a tag to a story",
            "aliases": ["/storytag"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "tag"],
        },
        "assess": {
            "description": "Get AI-suggested strength assessment for a story",
            "aliases": ["/storyassess", "/assessstory"],
            "nl_triggers": ["rate story", "how strong is story", "assess story"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "interview_prep": {
        "add": {
            "description": "Add a behavioral prep question, with optional comma-separated tags",
            "aliases": ["/prepadd", "/prepquestion", "/prep"],
            "nl_triggers": ["add a prep question", "create a prep question", "prep question:"],
            "flags": {**FLAG_TAGS},
            "requires_args": True,
            "arg_keys": ["text"],
        },
        "list": {
            "description": "List prep questions, optionally filtered by tag",
            "aliases": ["/preplist", "/prepquestions"],
            "nl_triggers": ["list my prep questions", "show my prep questions"],
            "flags": {"--tag": "tag", "--limit": "limit", "--offset": "offset"},
        },
        "tag": {
            "description": "Add a tag to a prep question",
            "aliases": ["/preptag"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "tag"],
        },
        "get": {
            "description": "Get a prep question with linked stories",
            "aliases": ["/prepget"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "link": {
            "description": "Link a story to a prep question with fit score (1-5)",
            "aliases": ["/preplink"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["question_id", "story_id", "fit_score"],
        },
        "unlink": {
            "description": "Unlink a story from a prep question",
            "aliases": ["/prepunlink"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["question_id", "story_id"],
        },
    },
    "interview_candidate": {
        "add": {
            "description": "Add a question to ask the interviewer; --category is required (e.g. Onboarding, Tech, Culture, Benefits, Logistics, Growth, Work-life)",
            "aliases": ["/candidateadd", "/candidatequestion"],
            "nl_triggers": ["add a candidate question", "add a question to ask", "question for interviewer:"],
            "flags": {**FLAG_CATEGORY},
            "requires_args": True,
            "arg_keys": ["text"],
        },
        "list": {
            "description": "List questions to ask interviewers, optionally filtered by category",
            "aliases": ["/candidatelist", "/candidatequestions"],
            "nl_triggers": ["list my candidate questions", "show questions to ask"],
            "flags": {**FLAG_CATEGORY, "--limit": "limit", "--offset": "offset"},
        },
        "categories": {
            "description": "List available question categories",
            "aliases": ["/candidatecategories"],
            "flags": {},
        },
        "get": {
            "description": "Get a candidate question by ID",
            "aliases": ["/candidateget"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "metric": {
        "start": {
            "description": "Start timing a measurement, e.g. /mstart commute-work bus (series, then optional tags). Creates the series on first use",
            "aliases": ["/mstart", "/metricstart"],
            "flags": {**FLAG_TAGS, "--note": "note"},
            "requires_args": True,
            "arg_keys": ["series", "rest"],
        },
        "stop": {
            "description": "Stop the running timer (optionally name the series); --ago 5m backdates the stop",
            "aliases": ["/mstop", "/metricstop"],
            "flags": {"--ago": "ago"},
            "arg_keys": ["series"],
        },
        "log": {
            "description": "Log a value or count, e.g. /mlog weight 80 --unit kg or /mlog coffee (no value counts one event)",
            "aliases": ["/mlog", "/metriclog"],
            "flags": {**FLAG_TAGS, "--note": "note", "--unit": "unit"},
            "requires_args": True,
            "arg_keys": ["series", "value"],
        },
        "open": {
            "description": "List running timers (unfinished starts); stale ones are flagged",
            "aliases": ["/mopen", "/metricopen"],
            "flags": {},
        },
        "history": {
            "description": "Recent metric entries, optionally for one series or tag",
            "aliases": ["/mhistory", "/metrichistory"],
            "flags": {"--tag": "tag", **FLAG_LIMIT, "--offset": "offset"},
            "arg_keys": ["series"],
        },
        "discard": {
            "description": "Discard a metric entry by ID (kept in the database, excluded from stats)",
            "aliases": ["/mdiscard", "/metricdiscard"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "travel_trip": {
        "list": {
            "description": "List trips: current (upcoming + ongoing, default), upcoming, ongoing, past or all; filter by tag or name",
            "details": _TRIP_OVERVIEW + " The first argument is the status filter.",
            "aliases": ["/trips", "/triplist"],
            "flags": {"--tag": "tag", "--q": "q", "--city": "city", "--country": "country", **FLAG_LIMIT},
            "arg_keys": ["status"],
        },
        "get": {
            "description": "Show a trip (by id or name): dates, legs, stays, itinerary, warnings, leave-home time and cost",
            "details": "The trip argument is an id or a name (the most relevant match is used). Planned and missed visits of an ended trip are hidden unless all_visits is true.",
            "aliases": ["/trip", "/tripget"],
            "flags": {"--all-visits": "all_visits"},
            "requires_args": True,
            "arg_keys": ["trip"],
        },
        "add": {
            "description": "Create a trip: name, then --start and --end dates (YYYY-MM-DD), optional travelers, tags, finance tags",
            "details": _TRIP_OVERVIEW,
            "aliases": ["/tripadd"],
            "flags": TRIP_FLAGS,
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "update": {
            "description": "Update a trip by ID: name, dates, travelers, preferences, notes, tags, finance tags, checklist note, photo album link",
            "details": _TRIP_OVERVIEW + " Passing tags replaces the whole tag list. Changing the dates does not retag existing expenses; use apply_tags. "
            "album is the trip's shared photo album URL (Google Photos, iCloud, Flickr, ...); an empty album clears it.",
            "aliases": ["/tripupdate"],
            "flags": {**TRIP_FLAGS, "--name": "name"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "delete": {
            "description": "Delete a trip and its legs; its stays and visits are kept (detached) with their notes and grades",
            "aliases": ["/tripdelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "costs": {
            "description": "Cost of a trip by ID: total (each charge once), by kind and per leg / stay / visit",
            "details": "Derived from linked finance transactions in EUR; transactions without an EUR amount are counted as unconverted, never as zero.",
            "aliases": ["/tripcosts"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "recap": {
            "description": "Recap of a trip (by id or name): spend, days, cities, visits done and missed, highlights and what is still to grade",
            "details": "Meant for after the trip. to_complete lists visited visits and stays that still lack a grade or notes; spend is derived from linked transactions.",
            "aliases": ["/triprecap"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["trip"],
        },
        "forecast": {
            "description": "Weather for a trip (by id or name): daily min/max and rain per city, for the days spent there",
            "details": "mode says where the days come from: forecast (the trip starts within 14 days), climate (further ahead: these are the weather of last "
            "year's same dates, not a prediction, so call it typical weather), actual or mixed (a finished trip), none (nothing "
            "to show, see message). Each day's status is ok, "
            "no_data (the weather service had no values yet) or out_of_range (too far ahead for the forecast, not asked yet). "
            "rain is true from the travel rain setting in mm (precip_mm). Each ok day also has feels_min_c/feels_max_c, wind_max_kmh, "
            "sunrise/sunset (local), precip_prob_max and precip_prob_am/pm/eve (rain probability % for the day and for 06-12, 12-18 and "
            "18-23; null for climate and actual days) and Alfred's own label: good, mixed, wet, hot or cold (first match wins: wet, hot, "
            "cold, mixed, good), windy (true above the user's wind limit) and part_labels (good/mixed/wet per day-part that has a probability). "
            "label_basis says where the label comes from: probability, or precip_mm for climate and actual days, which have no probability "
            "and so no mixed. Use the labels as they are: the limits are the user's travel settings. Days without values have no label.",
            "aliases": ["/tripweather"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["trip"],
        },
        "today": {
            "description": "What matters now on an ongoing trip: the next step with a countdown, today's schedule and visits to mark",
            "details": "The trip argument is an id or name; omit it for the ongoing trip. Use travel_visit update to mark a visit visited or missed.",
            "aliases": ["/today"],
            "flags": {},
            "arg_keys": ["trip"],
        },
        "other_events": {
            "description": "Calendar events during a trip (by id or name) that are not part of it: recurring ones with the dates to skip",
            "details": "recurring lists each event once with its dates inside the trip; skip one with event skip <event_id> <date>. "
            "one_off events cannot be skipped: move or delete them only when the user asks. Occurrences already skipped are left out. "
            "An event linked to a leg, stay or visit, or tagged with one of the trip's finance tags, counts as part of the trip.",
            "aliases": ["/tripevents"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["trip"],
        },
        "insights": {
            "description": "Travel per year: trips, days, nights, cities, countries, places visited, legs by mode and spend (EUR), plus all-time totals",
            "details": "A trip counts in the year it starts. Started trips only unless include_upcoming is true; tag keeps the trips carrying every given trip tag. "
            "Spend is each trip's overall cost (linked + tagged-not-linked charges), so a year adds up to its trips' Cost cards; unconverted charges are counted apart, never as zero.",
            "aliases": ["/tripinsights"],
            "flags": {"--include-upcoming": "include_upcoming", "--tag": "tag"},
        },
        "apply_tags": {
            "description": "Tag a trip's expenses with its finance tags and their place: trip id, then --ids comma-separated transaction ids",
            "details": "Each id must be an expense dated in the trip (widen with --before / --after days, up to 31). Its place is "
                       "the city it is linked to, else the only stay city that day; trip-review when not certain. Nothing "
                       "is guessed and nothing is taken off: tag only charges you are sure of, and add trip-review with "
                       "transaction_tag to the ones you are not. The portal's Apply trip tags lists every charge to mark or unmark.",
            "aliases": ["/tripapplytags"],
            "flags": {"--ids": "ids", "--before": "before", "--after": "after"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "travel_leg": {
        "add": {
            "description": "Add a leg to a trip: trip id, then mode; --from/--to, --departs/--arrives with --departs-tz/--arrives-tz",
            "details": _LEG_OVERVIEW,
            "aliases": ["/legadd"],
            "flags": LEG_FLAGS,
            "requires_args": True,
            "arg_keys": ["trip_id", "mode"],
        },
        "update": {
            "description": "Update a leg by ID (mode, origin, destination, times, carrier, number, booking ref, seat, notes)",
            "details": _LEG_OVERVIEW,
            "aliases": ["/legupdate"],
            "flags": {**LEG_FLAGS, "--mode": "mode"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "delete": {
            "description": "Delete a leg by ID",
            "aliases": ["/legdelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "link": {
            "description": "Link a finance transaction to a leg (a ticket, seat, baggage or change fee)",
            "details": _TRAVEL_LINK_DETAILS,
            "aliases": ["/leglink"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "transaction_id"],
        },
        "unlink": {
            "description": "Unlink a finance transaction from a leg",
            "aliases": ["/legunlink"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "transaction_id"],
        },
    },
    "travel_traveler": {
        "list": {
            "description": "Who travels on a trip (by id, name or next): label, age on the trip, needs",
            "details": _TRAVELER_OVERVIEW,
            "aliases": ["/travelers"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["trip"],
        },
        "add": {
            "description": "Add a traveller to a trip: trip, then a label (child, grandmother); --age or --birth-year, --needs",
            "details": _TRAVELER_OVERVIEW,
            "aliases": ["/traveleradd"],
            "flags": TRAVELER_FLAGS,
            "requires_args": True,
            "arg_keys": ["trip", "label"],
        },
        "update": {
            "description": "Update a traveller by ID (label, age, birth year, needs)",
            "details": _TRAVELER_OVERVIEW,
            "aliases": ["/travelerupdate"],
            "flags": {**TRAVELER_FLAGS, "--label": "label"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "delete": {
            "description": "Delete a traveller by ID",
            "aliases": ["/travelerdelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "favourite": {
        "list": {
            "description": "List favourites (artists, works, venues...): --kind, --rating, --state, --category, --family, --source, --q",
            "details": _FAVOURITE_OVERVIEW,
            "aliases": ["/favourites"],
            "flags": {"--kind": "kind", "--rating": "rating", "--state": "state", "--category": "category",
                      "--family": "family", "--source": "source", "--q": "q", **FLAG_LIMIT},
        },
        "add": {
            "description": "Add a favourite by name: --kind (default artist), --rating love/like/avoid, --family, --category",
            "details": _FAVOURITE_OVERVIEW,
            "aliases": ["/favouriteadd"],
            "flags": {"--kind": "kind", "--rating": "rating", "--family": "family", "--category": "category",
                      "--source": "source"},
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "rate": {
            "description": "Rate a favourite by ID: love, like or avoid (also --family, --category); confirms a suggestion",
            "details": _FAVOURITE_OVERVIEW,
            "aliases": ["/favouriterate"],
            "flags": {"--rating": "rating", "--family": "family", "--category": "category"},
            "requires_args": True,
            "arg_keys": ["id", "rating"],
        },
        "confirm": {
            "description": "Confirm a suggested favourite by ID",
            "aliases": ["/favouriteconfirm"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "remove": {
            "description": "Remove a favourite by ID; it is never suggested or imported again",
            "aliases": ["/favouriteremove"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "show": {
        "list": {
            "description": "List shows: --status, --category, --city, --from, --to, --outcome, --past",
            "details": _SHOW_OVERVIEW + " outcome (booked ones): upcoming, ask (past, not answered), attended, missed.",
            "aliases": ["/shows"],
            "flags": {"--status": "status", "--category": "category", "--city": "city", "--from": "date_from",
                      "--to": "date_to", "--outcome": "outcome", "--past": "past", **FLAG_LIMIT},
        },
        "get": {
            "description": "Show one show by ID",
            "details": _SHOW_OVERVIEW,
            "aliases": ["/show"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "add": {
            "description": "Save a show: a title, --category, --date, then --city, --venue, --price, --url and more",
            "details": _SHOW_OVERVIEW + " source=scout for the scout's finds; status new (default), interested or "
                       "dismissed (with --dismissed-reason). --performers is comma-separated. --city defaults to home.",
            "aliases": ["/showadd"],
            "flags": {**_SHOW_FLAGS, "--source": "source", "--status": "status",
                      "--dismissed-reason": "dismissed_reason"},
            "requires_args": True,
            "arg_keys": ["title"],
        },
        "update": {
            "description": "Update a show by ID (same flags as add, --grade 1-5 once attended)",
            "details": _SHOW_OVERVIEW,
            "aliases": ["/showupdate"],
            "flags": {**_SHOW_FLAGS, "--grade": "grade"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "interested": {
            "description": "Mark a show interesting, by ID; warns about calendar clashes",
            "aliases": ["/showinterested"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "dismiss": {
            "description": "Dismiss a show by ID (--reason); cancels its booking if it had one",
            "aliases": ["/showdismiss"],
            "flags": {"--reason": "reason"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "book": {
            "description": "Record a ticket bought, by ID: --date (runs), --time, --venue, --price, --timezone",
            "details": _SHOW_OVERVIEW + " --price is the total paid. --timezone (Europe/Madrid) when the venue is "
                       "in another zone than the user's.",
            "aliases": ["/showbook"],
            "flags": {"--date": "date", "--time": "time", "--venue": "venue", "--price": "price",
                      "--timezone": "timezone"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "attend": {
            "description": "The user went, by ID: --grade for the show, --venue-grade for the venue (1-5)",
            "aliases": ["/showattend"],
            "flags": {"--grade": "grade", "--venue-grade": "venue_grade"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "miss": {
            "description": "The user did not go, by ID",
            "aliases": ["/showmiss"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "budget": {
            "description": "The year's events money: budget, spent, committed to booked shows and left: --year",
            "aliases": ["/showbudget"],
            "flags": {"--year": "year"},
        },
    },
    "travel_idea": {
        "list": {
            "description": "List trip ideas (active by default): --status, --strategy, --season, --year, --city, --tag, --target-met",
            "details": _IDEA_OVERVIEW,
            "aliases": ["/ideas"],
            "flags": {"--status": "status", "--strategy": "strategy", "--season": "season", "--year": "year",
                      "--city": "city", "--tag": "tag", "--target-met": "target_met", **FLAG_LIMIT},
        },
        "get": {
            "description": "Show an idea by ID: details, the profile as this idea sees it, prices and their figures",
            "details": _IDEA_OVERVIEW,
            "aliases": ["/idea"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "add": {
            "description": "Add a trip idea: a title, then where, when, strategy, travellers, budget (see details)",
            "details": _IDEA_OVERVIEW,
            "aliases": ["/ideaadd"],
            "flags": IDEA_FLAGS,
            "requires_args": True,
            "arg_keys": ["title"],
        },
        "update": {
            "description": "Update an idea by ID (any field; an empty value clears it)",
            "details": _IDEA_OVERVIEW,
            "aliases": ["/ideaupdate"],
            "flags": {**IDEA_FLAGS, "--title": "title", "--status": "status"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "shortlist": {
            "description": "Shortlist an idea by ID",
            "aliases": ["/ideashortlist"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "drop": {
            "description": "Drop an idea by ID, with --reason",
            "aliases": ["/ideadrop"],
            "flags": {"--reason": "reason"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "book": {
            "description": "Mark an idea booked as a trip: idea id, then the trip (id, name or next)",
            "details": _IDEA_OVERVIEW,
            "aliases": ["/ideabook"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "trip"],
        },
        "delete": {
            "description": "Delete an idea by ID with its prices and links",
            "aliases": ["/ideadelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "price": {
            "description": "Log a price seen for an idea: --flights/--stay/--other EUR, --depart/--return, --source, --url, --note",
            "details": _IDEA_OVERVIEW,
            "aliases": ["/ideaprice"],
            "flags": IDEA_PRICE_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "prices": {
            "description": "The prices logged for an idea with the lowest, latest, normal price and target status",
            "details": _IDEA_OVERVIEW,
            "aliases": ["/ideaprices"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "travel_profile": {
        "get": {
            "description": "The travel profile and what planning needs from it: people with ages, airports, likes, the year's travel money, trips per year, free windows",
            "details": _PROFILE_OVERVIEW,
            "aliases": ["/travelprofile"],
            "flags": {},
        },
        "set": {
            "description": "Set travel profile defaults: --people, --airports, --max-hours-kids, --max-hours-adults, --direct-only, --likes, --dislikes, --notes",
            "details": _PROFILE_OVERVIEW,
            "aliases": ["/travelprofileset"],
            "flags": PROFILE_FLAGS,
        },
        "pto": {
            "description": "Days off a trip needs: workdays between two dates minus public holidays and planned days off",
            "details": _PROFILE_OVERVIEW,
            "aliases": ["/tripptodays"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["start", "end"],
        },
    },
    "travel_stay": {
        "add": {
            "description": "Add a stay: --place id or --hotel name, --check-in/--check-out with --tz; trip id as the argument",
            "details": _STAY_OVERVIEW,
            "aliases": ["/stayadd"],
            "flags": STAY_FLAGS,
            "arg_keys": ["trip_id"],
        },
        "update": {
            "description": "Update a stay by ID (place, times, zone, booking ref, notes, grade, trip)",
            "details": _STAY_OVERVIEW,
            "aliases": ["/stayupdate"],
            "flags": STAY_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "delete": {
            "description": "Delete a stay by ID",
            "aliases": ["/staydelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "link": {
            "description": "Link a finance transaction to a stay (deposit, balance, city tax)",
            "details": _TRAVEL_LINK_DETAILS,
            "aliases": ["/staylink"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "transaction_id"],
        },
        "unlink": {
            "description": "Unlink a finance transaction from a stay",
            "aliases": ["/stayunlink"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "transaction_id"],
        },
    },
    "travel_link": {
        "add": {
            "description": "Save a link: the address, then --trip, --place, --city or --country (an id or a name), optional --title, --kind, --notes",
            "details": _LINK_OVERVIEW,
            "aliases": ["/linkadd"],
            "flags": LINK_FLAGS,
            "requires_args": True,
            "arg_keys": ["url"],
        },
        "list": {
            "description": "List the links of a trip, place, city or country: --trip, --place, --city or --country (an id or a name)",
            "details": _LINK_OVERVIEW,
            "aliases": ["/links", "/linklist"],
            "flags": LINK_FLAGS,
        },
        "update": {
            "description": "Update a link by ID (url, title, kind, notes); a blank value clears the title or notes",
            "details": _LINK_OVERVIEW + " Changing the url fetches the new page's title and thumbnail.",
            "aliases": ["/linkupdate"],
            "flags": LINK_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "delete": {
            "description": "Delete a link by ID",
            "aliases": ["/linkdelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "suggest": {
            "description": "Where to look for links for a trip: its home and stayed cities and their countries, with the links already saved",
            "details": (
                "Returns the cities and countries worth researching and what is saved already. Alfred never searches the web: "
                "search for official tourism sites and tips yourself, show the candidates to the user and add only the ones "
                "they pick with travel_link add. Skip addresses already saved."
            ),
            "aliases": ["/linksuggest"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["trip"],
        },
    },
    "travel_visit": {
        "add": {
            "description": "Plan or log a visit: place id or name, then --trip, --date, --time, --status, --grade, --notes",
            "details": _VISIT_OVERVIEW,
            "aliases": ["/visitadd"],
            "flags": VISIT_FLAGS,
            "requires_args": True,
            "arg_keys": ["place"],
        },
        "note": {
            "description": "Add a timestamped note to the latest visit of the ongoing trip that has already started",
            "details": "Appends '[date HH:MM] text' to that visit's notes. Older visits are edited with update. Nothing is written when no visit has started yet.",
            "aliases": ["/tnote"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["text"],
        },
        "list": {
            "description": "List visits, optionally for a trip, a place or a status; --no-trip true for the wishlist and home-city visits",
            "details": _VISIT_OVERVIEW,
            "aliases": ["/visits", "/visitlist"],
            "flags": VISIT_LIST_FLAGS,
        },
        "update": {
            "description": "Update a visit by ID (status, day, time, grade, notes, trip, place)",
            "details": _VISIT_OVERVIEW + " Moving a graded visit back to planned or missed drops its grade.",
            "aliases": ["/visitupdate"],
            "flags": VISIT_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "visited": {
            "description": "Mark a visit as visited, optionally with --grade 1-5 and --notes",
            "aliases": ["/visited"],
            "flags": {"--grade": "grade", "--notes": "notes", "--date": "date"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "missed": {
            "description": "Mark a planned visit as missed, optionally with --notes",
            "aliases": ["/missed"],
            "flags": {"--notes": "notes"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "delete": {
            "description": "Delete a visit by ID",
            "aliases": ["/visitdelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "link": {
            "description": "Link a finance transaction to a visit (a meal, an entry fee)",
            "details": _TRAVEL_LINK_DETAILS,
            "aliases": ["/visitlink"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "transaction_id"],
        },
        "unlink": {
            "description": "Unlink a finance transaction from a visit",
            "aliases": ["/visitunlink"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "transaction_id"],
        },
    },
    "routine": {
        "add": {
            "description": "Create a daily-life routine (a named list of timed steps); give a recurrence rule for a scheduled one",
            "details": _ROUTINE_OVERVIEW,
            "aliases": ["/routineadd"],
            "flags": ROUTINE_FIELD_FLAGS,
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "list": {
            "description": "List routines, next one first, with their steps, events, next_date and finished (all its events are over)",
            "aliases": ["/routinelist", "/routines"],
            "flags": {"--active": "active"},
        },
        "get": {
            "description": "Get one routine with its steps and each step's checklist note (id, title, content)",
            "aliases": ["/routineget"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "update": {
            "description": "Update a routine's name, description, active flag or recurrence rule by ID",
            "details": "recurrence_rule and starts_on are set or cleared together (empty value clears). " + _ROUTINE_KIND_RULE,
            "aliases": ["/routineupdate"],
            "flags": ROUTINE_FIELD_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "delete": {
            "description": "Delete a routine and its steps; events attached to it are kept and detached",
            "aliases": ["/routinedelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "add_step": {
            "description": "Add a step to a routine: routine_id, then the title; timing via anchor+offset or a window",
            "details": _ROUTINE_STEP_DETAILS,
            "aliases": ["/routinestepadd"],
            "flags": ROUTINE_STEP_FLAGS,
            "requires_args": True,
            "arg_keys": ["routine_id", "title"],
        },
        "update_step": {
            "description": "Update a routine step by step ID; setting one timing form clears the other",
            "details": _ROUTINE_STEP_DETAILS,
            "aliases": ["/routinestepupdate"],
            "flags": ROUTINE_STEP_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "delete_step": {
            "description": "Delete a routine step by step ID",
            "aliases": ["/routinestepdelete"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "attach": {
            "description": "Attach an event-based routine to a calendar event series (all occurrences get its steps)",
            "details": "id is the routine id, event_id the calendar event. Scheduled routines (with a recurrence rule) cannot be attached.",
            "aliases": ["/routineattach"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id", "event_id"],
        },
        "detach": {
            "description": "Detach whatever routine is attached to a calendar event",
            "aliases": ["/routinedetach"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["event_id"],
        },
    },
    "activity": {
        "add": {
            "description": "Add an optional activity for spare time (read a book, gym, draw); not a task",
            "details": _ACTIVITY_DETAILS,
            "aliases": ["/activityadd"],
            "flags": ACTIVITY_FIELD_FLAGS,
            "requires_args": True,
            "arg_keys": ["title"],
        },
        "list": {
            "description": "List active activities, optionally by tag, search text or including archived ones",
            "aliases": ["/activitylist", "/activities"],
            "flags": {"--tag": "tag", "--search": "search", "--archived": "archived", **FLAG_LIMIT},
        },
        "update": {
            "description": "Update an activity by ID; an empty value clears an optional field",
            "details": _ACTIVITY_DETAILS,
            "aliases": ["/activityupdate"],
            "flags": ACTIVITY_FIELD_FLAGS,
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "log": {
            "description": "Log that an activity was done now (or at done_at), optionally with the minutes spent",
            "details": (
                "Logging is what counts as done. minutes is a whole number of minutes entered by hand (never timed); "
                "done_at is an ISO datetime to catch up on something done earlier (not in the future); note is free text."
            ),
            "aliases": ["/activitylog"],
            "flags": {"--minutes": "minutes", "--note": "note", "--at": "done_at"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "history": {
            "description": "Show the logged times of an activity, newest first",
            "aliases": ["/activityhistory"],
            "flags": {**FLAG_LIMIT, "--offset": "offset"},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "archive": {
            "description": "Archive an activity: hidden from suggestions, logs are kept",
            "aliases": ["/activityarchive"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
        "unarchive": {
            "description": "Bring an archived activity back",
            "aliases": ["/activityunarchive"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["id"],
        },
    },
    "place": {
        "add": {
            "description": "Add a place: name, then --kind, --city (default home city), --everyday, --address, --hours, --sells, --from (travel minutes), --tags",
            "details": _PLACE_DETAILS,
            "aliases": ["/placeadd"],
            "flags": PLACE_FIELD_FLAGS,
            "requires_args": True,
            "arg_keys": ["name"],
        },
        "list": {
            "description": "List places: --view everyday (default, with today's hours), visited, planned or all; filter by --kind, --sells, --city, --tag, --min-grade",
            "details": _PLACE_DETAILS + (
                " The argument searches names (and addresses). everyday: the everyday places and Home, filters kind, "
                "sells, all. visited: places with a visited visit or a stay begun, with their grade and tags. planned: a planned "
                "visit or a future stay and nothing visited yet. all: every place. "
                "city, country, tag, min_grade and ungraded (true: no grade yet) filter visited, planned and all. --all true includes archived places."
            ),
            "aliases": ["/places", "/placelist"],
            "flags": PLACE_LIST_FLAGS,
            "arg_keys": ["q"],
        },
        "show": {
            "description": "Show a place (id or name) with its hours, what it sells, travel times, grade, visits and stays",
            "details": _PLACE_DETAILS,
            "aliases": ["/place", "/placeshow"],
            "flags": PLACE_LOOKUP_FLAGS,
            "requires_args": True,
            "arg_keys": ["place"],
        },
        "update": {
            "description": "Update a place (id or name): --name, --kind, --city, --address, --hours, --sells, --from, --tags, --everyday",
            "details": _PLACE_DETAILS + (
                " Here --city moves the place to that city (name it by id when the name is ambiguous). --everyday "
                "false takes it off the everyday list, the place stays. --active false archives it."
            ),
            "aliases": ["/placeupdate"],
            "flags": {**PLACE_FIELD_FLAGS, "--name": "name"},
            "requires_args": True,
            "arg_keys": ["place"],
        },
        "grade": {
            "description": "Grade a place 1-5 after going there: place then grade, optional --date (default today) and --notes",
            "details": (
                "Saves a visited visit with no trip, so any place can be graded, the home town's restaurants included; "
                "the place's grade is the average of its graded visits and stays. place is an id or a name (see "
                "place add). For a visit during a trip use travel_visit instead."
            ),
            "aliases": ["/placegrade"],
            "flags": {**PLACE_LOOKUP_FLAGS, "--grade": "grade", "--date": "date", "--notes": "notes"},
            "requires_args": True,
            "arg_keys": ["place"],
        },
        "archive": {
            "description": "Archive a place (id or name): hidden from lists and pickers, its history is kept",
            "aliases": ["/placearchive"],
            "flags": PLACE_LOOKUP_FLAGS,
            "requires_args": True,
            "arg_keys": ["place"],
        },
        "unarchive": {
            "description": "Bring an archived place back",
            "aliases": ["/placeunarchive"],
            "flags": PLACE_LOOKUP_FLAGS,
            "requires_args": True,
            "arg_keys": ["place"],
        },
        "delete": {
            "description": "Delete a place (id or name); refused while it has travel times, visits or stays",
            "aliases": ["/placedelete"],
            "flags": PLACE_LOOKUP_FLAGS,
            "requires_args": True,
            "arg_keys": ["place"],
        },
    },
    "day_plan": {
        "get": {
            "description": "Everything needed to plan a day or a week: timeline, routines, tasks, study, shopping, work and office",
            "details": _DAY_PLAN_GET_DETAILS,
            "aliases": ["/dayplan"],
            "flags": {"--date": "date", "--days": "days", "--work": "work_minutes"},
            "arg_keys": ["date"],
        },
        "save": {
            "description": "Save the agreed plan for one or more dates; a date saved again keeps the old version in history",
            "details": _DAY_PLAN_SAVE_DETAILS,
            "aliases": ["/dayplansave"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["days"],
        },
        "get_saved": {
            "description": "Load the saved plan of every date in a range (a whole week in one call)",
            "details": "from and to are YYYY-MM-DD (to defaults to from; at most 62 days). version loads that version instead of the active one.",
            "aliases": ["/dayplansaved"],
            "flags": {"--to": "to", "--version": "version"},
            "requires_args": True,
            "arg_keys": ["from"],
        },
        "miss": {
            "description": "Mark a block of a date's saved plan as not done (the task stays open and can be planned again)",
            "details": _DAY_PLAN_MISS_DETAILS,
            "aliases": ["/dayplanmiss"],
            "flags": {"--ref": "ref_id", "--kind": "kind", "--title": "title", "--start": "start"},
            "requires_args": True,
            "arg_keys": ["date"],
        },
        "done": {
            "description": "Mark a block of a date's saved plan as done (distinguishes done from never marked)",
            "details": _DAY_PLAN_MISS_DETAILS,
            "aliases": ["/dayplandone"],
            "flags": {"--ref": "ref_id", "--kind": "kind", "--title": "title", "--start": "start"},
            "requires_args": True,
            "arg_keys": ["date"],
        },
        "undone": {
            "description": "Undo a done mark on a block of a date's saved plan",
            "details": _DAY_PLAN_MISS_DETAILS,
            "aliases": ["/dayplanundone"],
            "flags": {"--ref": "ref_id", "--kind": "kind", "--title": "title", "--start": "start"},
            "requires_args": True,
            "arg_keys": ["date"],
        },
        "edit": {
            "description": "Replace the blocks in a time slice of already saved days without resending the whole days",
            "details": _DAY_PLAN_EDIT_DETAILS,
            "aliases": ["/dayplanedit"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["days"],
        },
        "review": {
            "description": "Per item: how many times it was planned, done, missed or left unmarked over a week",
            "details": _DAY_PLAN_REVIEW_DETAILS,
            "aliases": ["/dayplanreview"],
            "flags": {"--to": "to"},
            "requires_args": True,
            "arg_keys": ["from"],
        },
        "unmiss": {
            "description": "Undo a not-done mark on a block of a date's saved plan",
            "details": _DAY_PLAN_MISS_DETAILS,
            "aliases": ["/dayplanunmiss"],
            "flags": {"--ref": "ref_id", "--kind": "kind", "--title": "title", "--start": "start"},
            "requires_args": True,
            "arg_keys": ["date"],
        },
        "history": {
            "description": "List every saved version of one date's plan, newest first",
            "aliases": ["/dayplanhistory"],
            "flags": {},
            "requires_args": True,
            "arg_keys": ["date"],
        },
        "settings": {
            "description": "Show the planning preferences (wake/sleep time, work target, office goal)",
            "aliases": ["/planningsettings"],
            "flags": {},
        },
        "set_settings": {
            "description": "Change planning preferences; an empty value resets one to its default (unset)",
            "details": _PLANNING_SETTINGS_DETAILS,
            "aliases": ["/planningset"],
            "flags": PLANNING_SETTINGS_FLAGS,
        },
    },
}

def _build_registry() -> Dict[str, CommandMetadata]:
    """Builds a flat O(1) lookup table: alias -> metadata."""
    registry = {}
    for cmd_type, actions in COMMAND_DEFINITIONS.items():
        for action_name, config in actions.items():
            actual_action = config.get("action", action_name)
            meta = CommandMetadata(
                type=cmd_type,
                action=actual_action,
                flags=config.get("flags", {}),
                requires_args=config.get("requires_args", False),
                arg_keys=config.get("arg_keys", []),
                implicit_flags=config.get("implicit_flags", {}),
                description=config.get("description", ""),
                nl_triggers=config.get("nl_triggers", []),
            )
            for alias in config["aliases"]:
                registry[alias.lower()] = meta
    return registry

COMMAND_REGISTRY = _build_registry()


def _build_nl_trigger_index() -> List[tuple]:
    """Flat list of (trigger_phrase, primary_alias), longest phrase first so a more
    specific trigger always wins over a shorter, more generic one that also matches."""
    index = []
    for actions in COMMAND_DEFINITIONS.values():
        for config in actions.values():
            primary_alias = config["aliases"][0]
            for trigger in config.get("nl_triggers", []):
                index.append((trigger.lower(), primary_alias))
    index.sort(key=lambda pair: len(pair[0]), reverse=True)
    return index

NL_TRIGGER_INDEX = _build_nl_trigger_index()
