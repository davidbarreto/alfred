---
name: alfred-trip-itinerary
description: Plan what to do on a trip registered in Alfred and save it as a day-by-day schedule of planned visits. Reads the trip's dates, legs, stays and reservations, asks about pace and interests, researches sights, food and activities near where the user is staying, checks opening days and booking needs, reads the forecast (or typical weather) to put outdoor plans on good days and suggest weather-fitting ideas, warns about visits that don't suit someone in the group (age limits, too much walking, stairs, access), including visits the user added themselves, drafts each day around the fixed times, confirms, then saves the visits (and their places' hours) with Alfred's travel tools. Also replans an existing itinerary, runs a weather check before or during the trip, and reworks an ongoing trip's day after a change (rain, a heatwave, a closure, a missed morning). Use whenever the user asks what to do, see or eat on a trip, wants an itinerary, a day plan or ideas for a destination they are going to, even without saying "itinerary", or asks whether a trip or visit is OK for the kids, an older relative or anyone else going. Not for choosing where to go or finding prices (the trip finder), nor for registering bookings (alfred-trips).
---

# Planning a trip's itinerary with Alfred

Use when the user wants to know **what to do on a trip**: an itinerary, a plan for each day, ideas for things to see, eat or do. You turn a trip that exists in Alfred into a schedule of **planned visits**, one per thing to do, each with a day and an approximate time. Alfred stores, you research and propose; nothing is written before the user's OK.

The trip must be **registered first**: its dates, legs and stays are what the plan is built around. If it isn't in Alfred yet, offer to register it with alfred-trips, then come back. If the user only has a destination and no dates yet, give a short list of highlights in the reply and say a full plan needs the trip registered.

## Keep it cheap

Everything you read stays in the conversation and is paid for again on every later turn.

- **Search, don't crawl.** Use search results (titles, snippets) to build the candidate list. Open a page only to check a fact you will put in the plan: opening days and hours, whether booking is needed, a ticket price. One page per fact, the official site first.
- **Use Alfred before the web.** What the user already liked, planned or graded is in Alfred and costs almost nothing to read.
- **Research only what the plan needs.** For a 3-day trip, about 12 to 15 candidates is plenty; you are not writing a guidebook.

## Flow

1. **Load the trip.** `alfred_travel_trip get` (by id or name; `list` with `status` = `current` when the user didn't say which). From it, take:
   - **days and their fixed points**: arrival and departure times of each leg (a flight landing at 14:00 leaves an afternoon, not a day), check-in and check-out of each stay;
   - **where they sleep each night**: the stay's hotel and city is the starting point of each day; a trip with several stays has a base per stretch;
   - **what is already planned**: existing visits (reservations, tickets). These are fixed; plan around them and never add them twice;
   - **who is going** (`travelers`: kids and their ages change everything; see *Who is going*) and the trip's `preferences` and `notes`.
2. **Learn the user's taste**, cheapest first:
   - the trip's `preferences` field (a previous run may have saved them);
   - places they graded well before: `alfred_place list` with `view` = `visited` and `min_grade` = `4` (look at the kinds and tags, not every row);
   - places they already want to see there: `alfred_travel_visit list` with `no_trip` = `true` (a planned visit with no trip is the user's own wishlist of places); keep the ones in the trip's cities;
   - then ask, in **one** short message, only what is still unknown: pace (relaxed, balanced, packed), interests (museums, food, nature, nightlife, shopping, kids' activities), must-dos, things to avoid, rough budget for activities, and any mobility limits. Offer defaults so the user can just say "fine".
   Save the answers to the trip with `alfred_travel_trip update` `preferences` (after the plan is confirmed), so the next run doesn't ask again.
3. **Research candidates** near each base:
   - Booking.com `attractions_search` for tours, tickets and activities in the city;
   - web search for sights, neighbourhoods, food (a local specialty, a market, one or two well-reviewed restaurants near the plan for each day) and seasonal things happening **on the trip's dates** (festivals, Christmas markets, events);
   - for each candidate you keep, check what can break the plan: **closing days** (many museums close on Mondays), **hours** on the trip's dates, **public holidays** there, whether **booking ahead** is needed or wise (and how far ahead), and rough price.
   - **Weather**: read it for every day and base city, as *Weather* below explains, before building the days.
4. **Build the days.** Rules of thumb, adjusted to the user's pace:
   - **Anchor, then fill.** Put the fixed points first (legs, check-in/out, reservations), then fit the rest around them.
   - **One area per half-day.** Group things that are close to each other and to the base; don't zigzag across the city. Never invent travel times: describe distance qualitatively ("10 minutes' walk", "across town, take the metro") only when the source says so, otherwise just keep things in the same area.
   - **Pace**: relaxed = 1 main thing + 1 light thing a day; balanced = 2 main + 1 light; packed = 3 main. Kids: shorter blocks, a park or playground, an early dinner.
   - **Travel days are light**: arrival day = something near the stay and dinner; departure day = only what fits before leaving for the station or airport, with margin.
   - **Meals**: a lunch and a dinner suggestion per full day, near where the user will be at that time. Mark them as suggestions unless booked.
   - **Respect the clock**: each visit within its opening hours, with time for the visit itself (say ~2 h for a big museum, ~1 h for a church or viewpoint) and a buffer between.
   - **Weather decides the order**: outdoor things (parks, viewpoints, walking tours, beaches, boat trips) go on the best days, indoor things on the worst; within a day, see *Weather*.
   - **One backup per day** (rain, a closure, tiredness): an indoor alternative nearby, kept in the notes rather than as a visit.
5. **Draft and confirm.** Show one compact plan and wait for the OK:
   - per day: date and weekday, base, the weather in a few words (`15°/11°, 70% rain, windy`, or `typical: 14°/8°, often wet` beyond the forecast), the fixed points, then each visit with approximate time, place, kind, and one line of why (ties it to their taste);
   - flags: **book ahead** (with the deadline: "book by 2 January, sells out"), **closed on**, **cash only**, **price**;
   - the **traveller warnings** (see *Who is going*), next to the visit they concern, including visits that were already on the trip;
   - the backup for each day;
   - what is assumed or unknown, and the sources for hours and booking facts.
   Change it as the user asks; show only the days that changed.
6. **Save**, after the OK:
   1. `alfred_travel_visit add` for each visit: `place` (the name), `kind`, `city`, `country`, `trip`, `date`, `time` (approximate, to order the day), `status` = `planned`, and `notes` with the why, the booking flag and the day's backup. An existing place with that name in that city is reused.
   2. For places whose hours you checked: `alfred_place update` with `opening_hours` (and `maps_url` or `coordinates` when you have them; the weather is read from a place's coordinates). Give `city` so the right place is found. Add the place's weather tag (`indoor`, `outdoor` or `covered`, see *Weather*) to its `tags`; `tags` replaces the whole list, so read the place first (`show`) and keep its existing tags.
   3. `alfred_travel_trip update` with the `preferences` learned in step 2 (merge with what was there; don't erase it).
   4. **Book-ahead items**: list them with their deadlines and offer to add reminders (`alfred_reminder`); create them only if the user says yes.
   5. **Weather check**: when the trip starts more than a week away, offer a reminder for about 5 days before departure to run a weather check (see *Weather*); create it only if the user says yes.
7. **Check and report.** `alfred_travel_trip get` again: the itinerary should read day by day with no clashes against legs or stays; fix what its `warnings` point at. Report in a few lines: visits saved per day, what to book and by when, and what is still uncertain.

## Who is going

A plan that suits one traveller can be impossible for another: an 18+ bar with a 12-year-old, 300 steps up a tower with a grandmother who has bad knees, a 4-hour museum with a toddler. Check **every planned visit on the trip** against the people on it, not only the ones you propose: the visits the user added themselves are where these problems usually hide.

**The group.** Read `travelers` (free text: relations, ages, limits). Each person needs an age (or age group) and any limit: mobility (knees, a wheelchair, a walking stick), a stroller, pregnancy, heat sensitivity, fear of heights. When something is missing, ask once and, after the OK, save it back to `travelers` in the same style (relations and ages, never names unless the user writes them).

**What to check for each visit**, from the place's own rules page first, then reviews:

| Kind | Examples | Severity |
| --- | --- | --- |
| Entry rules | 18+ only (bars, casinos, clubs, some wine tastings and shows), a minimum age or height (climbing, kayaking, rides, some tours), no children at a restaurant, ID required | **blocker**: someone can't get in |
| Effort | long walking, steep streets, many stairs with no lift, uneven cobbles, a long standing or queuing time, a long hike | **warning** for the person concerned |
| Access | not step-free, no lift, no stroller allowed inside, nowhere to sit | **warning**, or **blocker** for a wheelchair |
| Fit | a long, quiet museum for small kids, a late show past bedtime, adult or frightening content, a long tasting menu | **warning** |
| Weather × person | a hot afternoon outdoors with a baby or an older person, a cold evening boat trip | **warning** (with *Weather*) |

**The day as a whole**, not only each visit: too much walking in one day for the slowest person, two heavy days in a row, no break or place to sit, no nap time for a toddler. Say it once per day, not per visit.

**Giving the warning.** Name the person, the problem and the source: "⚠ Bairro Alto bar crawl: 18+ (official site), the child is 12." Then offer a fix: a version that works for everyone (the lift instead of the stairs, a tuk-tuk up the hill, the kids' tour), a split (grandma rests in the café at the bottom while the others climb), another day or another place. A blocker always needs a fix or the user's explicit "keep it"; a warning only needs to be seen. When a rule couldn't be confirmed, say "check the age policy before going" rather than guess.

**Remember what you learned.** After the OK, add the facts to the place's `tags` (keeping its existing ones) so the next check is free: `18+`, `min-age-8`, `min-height-120`, `stairs`, `step-free`, `stroller-ok`, `no-stroller`, `long-walk`. Write the warning and the chosen fix in the visit's `notes`.

**A check on its own.** When the user asks whether the trip is fine for the group ("is this OK for the kids?", "check my Lisbon trip for grandma"), run only this section on the trip's planned visits and report blockers first, then warnings, then the busiest days; change nothing without the OK.

## Weather

The weather changes what is worth doing, so treat it as an input to the plan, not a line in the report.

**Reading it.** `alfred_weather` with `location` (the base city) and `date` gives one day: max and min temperature, feels-like, rain probability, max wind and a description. It forecasts about two weeks ahead and fails for later dates: then don't retry, use the climate instead (one web search for the city's typical weather that month: average temperatures, rainy days, daylight) and say the plan uses typical weather. On a multi-city trip, read each day for the city the user is in that day.

**Labelling each day**, from the forecast (or the typical weather), so the plan can act on it:

| Label | When | What it means for the day |
| --- | --- | --- |
| good | rain under 30%, wind under 30 km/h, comfortable | the outdoor highlights go here: viewpoints, walking tours, parks, boat trips, beaches |
| mixed | rain 30–60% | outdoor things that can be cut short or have shelter nearby; an indoor backup next to each |
| wet | rain over 60%, or wind over 40 km/h | indoor day: museums, covered markets, food halls, churches, thermal baths, cooking classes, shopping streets with arcades, a long lunch |
| hot | max 32 °C or more | outdoor things early morning and after 18:00, indoor or shade at midday, water and beach in the late afternoon |
| cold | feels-like under 5 °C | shorter outdoor blocks, warm breaks (a cafe, a market), indoor evenings |

The forecast is per day, not per hour, so a 50% day may be a wet morning and a dry afternoon: don't promise which half. Look up sunset only when it matters (a viewpoint at golden hour, short winter days that end outdoor plans by 17:00).

**Suggesting things because of the weather.** Don't only shuffle the plan: the weather can bring new ideas. A wet day is a good time for the cooking class, the long museum, the thermal baths or a food tour the user would otherwise skip. A clear warm evening suits a rooftop bar, a sunset viewpoint or an open-air concert. A hot day suits a beach, a lake or a river trip. Propose one or two such additions per affected day, matching the user's interests, and say they come from the weather.

**Weather tags on places**, so later changes are quick: `indoor` (museum, church, food hall), `outdoor` (park, viewpoint, beach, walking tour) or `covered` (a market or an attraction that is partly sheltered). With them, a rainy day's outdoor visits are found by reading the plan, without new research.

**Weather check** (a run of this skill some days before the trip, or each morning during it):
1. `alfred_travel_trip get`, then the forecast for each remaining day.
2. Compare: an `outdoor` visit on a day now labelled wet, hot or cold; a day that turned good with only indoor plans; a booked visit (`booked` in its notes) exposed to the weather.
3. Propose the smallest fix: swap two days, move the outdoor visit to the best day left, or replace it with its backup or a weather idea. Never move a booked visit; say what is at risk instead (and whether the booking can be changed).
4. Show only the days that change, before and after, and save with `alfred_travel_visit update` after the OK. When nothing needs to change, say so in one line.

## Replanning

- **An existing plan**: read the trip's planned visits first. Move them with `alfred_travel_visit update` (`date`, `time`), drop them with `delete`, and add only what is new. Show the before and after for the days that change.
- **During the trip** (the trip is ongoing): start from `alfred_travel_trip today`. Mark what was skipped as `missed` (`alfred_travel_visit missed`) or move it to a later day, reshuffle only today and tomorrow, and prefer what is close to where the user is now. Keep it short: the user is on their phone, out and about.

## Conventions

- **Nothing without the OK**: no visit, place change, preference or reminder is written before the user confirms. The skill never books, buys tickets or pays for anything: it says what to book and where.
- **Facts carry a source.** Hours, closing days, prices and booking rules come from a page you read (official site preferred) and the draft says where. When you couldn't confirm a fact, say "check before going" rather than guess.
- **Place kinds**: museum, attraction (sights, viewpoints, monuments), activity (tours, classes, experiences), park, restaurant, cafe, venue (concerts, theatre), market, shop. A hotel is a stay, never a visit.
- **Places are not everyday places**: for restaurant, cafe, shop, park and venue on a trip, set `everyday` = `false` when the place tool asks for it.
- **Times** are local wall times at the destination, approximate unless booked; write `booked` in the notes for a real reservation time.
- **Don't overfill.** Fewer, well-placed visits beat a packed list the user will abandon on day one. When in doubt, leave a free afternoon and say so.
