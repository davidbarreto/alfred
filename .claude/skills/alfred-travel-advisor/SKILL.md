---
name: alfred-travel-advisor
description: Suggest where to go next and find what a trip would cost, on top of Alfred's travel module. Reads the travel profile (who may travel, airports, flight limits, likes), past trips and grades, the wishlist, the year's travel money and the free windows (school breaks, days off, long weekends), then proposes 3-5 options with costs, sources and trade-offs, saves the chosen ones as trip ideas, logs the prices it finds, and runs deal hunts against price targets. Use when the user asks for trip ideas, where to go for a break, a winter or summer trip, a trip with the kids, what a trip would cost, whether a price is good, or for cheap flights and deals. Not for registering a booked trip (alfred-trips) or for what to do once there (alfred-trip-itinerary).
---

# Suggesting trips with Alfred

Use when the user wants to know **where to go, when, and what it would cost**: open-ended ("ideas for the summer"), one destination ("what would Seville cost in March?"), or a hunt for a good price on trips already on the list. Alfred stores the facts and computes the numbers; you search, compare and propose. Nothing is written before the user's OK, and you never book, pay, create accounts or send email.

Where the other skills stop and this one starts: **alfred-trips** records a trip that is booked or happened (narrow, exact searches); **alfred-trip-itinerary** plans the days of a registered trip; this skill works months before, with nothing decided, and its searches are deliberately broad. When the user books an idea, hand over to alfred-trips with the booking, then run `alfred_travel_idea book <idea> <trip>`.

## Ground rules

- **Facts and numbers come from Alfred; you never invent one.** Ages, the year's travel money, free windows, days off needed, price figures (lowest, latest, normal, target met) are computed by Alfred: read them, quote them, do not recompute them.
- **Every price has a date and a source.** "About 120 for the flight (Google Flights, seen today)" is an estimate; "120" alone is a claim. A live price is never guaranteed, and you never call something a deal without a source and a comparison (the normal price, Google's own low/typical/high, or the target).
- **The user decides the money.** Propose a budget for the trip, never assume it. The budget is per trip and confirmed.
- **Keep it cheap.** Shortlist destinations from taste and season with no searching, then research a handful in depth. One flight search and one stay search per candidate and date window, not a crawl.
- **No personal data in this skill's files; synthetic examples only.** Personal facts live in Alfred (profile, memories, ideas).

## Tools

Everything goes through MCP. Read a tool's description before its first use in a session.

- Read: `alfred_travel_profile get` (the first call of every session), `alfred_travel_idea list` / `get` / `prices`, `alfred_travel_trip list` (`status` = `past`, `upcoming`, `all`) and `insights`, `alfred_place list` (`view` = `visited`, `min_grade` = 4) and `alfred_travel_visit list` (`no_trip` = true: the wishlist), `alfred_note search "Travel review"`, `alfred_memory list` (`topic` = `travel`).
- Write (only after the user agrees): `alfred_travel_idea add` / `update` / `shortlist` / `drop` / `price` / `book`, `alfred_travel_link add --idea <id>` (a deal page, a hotel, an article), `alfred_travel_profile set`, `alfred_memory add`, `alfred_note add`, and a `travel` budget on the finance tag (`alfred_finance budget_set`) when the user wants one.
- Search: Booking.com `accommodations_search` and `accommodations_room_search` for real stay prices on given dates, `attractions_search` for activities, web search for flights, deals and destinations, and narrow Gmail searches (sender and route, snippets only) for price-alert emails.

## The profile and the free windows

`alfred_travel_profile get` returns, computed by code:

- **people** with their ages today (the idea's `effective_profile` gives ages at its window), **airports**, the longest flight with and without kids, direct only, likes, dislikes, notes. These are the defaults: an idea may override any of them, and `effective_profile` says which come from the idea.
- **budget**: the year's travel money (`year_budget_eur`: the monthly budget on the `travel` finance tag times 12), spent so far, committed to upcoming trips and booked ideas, and `left_eur`. No `travel` budget (`budget_set` false) means you ask the user for this trip's budget and offer to set a `travel` tag budget.
- **trips per year** and the **season split** of the last three years: the user's pattern. Say when a suggestion repeats it or breaks it on purpose.
- **free_windows**: school breaks, days off and long weekends merged, each with `pto_days_needed`. Propose dates inside a window first; for any other range call `alfred_travel_profile pto <start> <end>` and say how many days of leave it takes. The notes in `notes_for_skill` say what is missing (school breaks not entered, no days off entered, no holiday calendar): tell the user once, do not treat it as an error.

When the user states something lasting ("we don't do flights over four hours with the little one"), offer to save it: a profile field when it is a default (`alfred_travel_profile set`), a memory with `topic` travel when it is a fact about them. Confirm before writing. Say when you change a default while ideas are open: every idea that does not override it follows.

## Session shapes

1. **Where next?** Open-ended. Read the profile, the free windows, the last years' pattern, the wishlist and the open ideas. Ask only what is missing: who goes (picked from the profile's people), which window, the mood (beach, city, snow, nature, culture), anything to avoid, and the trip's budget (propose one from `left_eur`, split by the trips already planned; the user confirms). Shortlist 6-8 destinations from taste and season, research the 3-5 that fit, propose.
2. **Check this idea.** One destination or one existing idea: the rough cost for the window, the best dates inside it, fit with the budget, the people and the flight limit, and what to watch (peak prices, weather, closures). Log the prices you found with `alfred_travel_idea price` once the user agrees.
3. **Deal hunt.** For ideas with a strategy other than `plan`: read each idea's `figures`, look for new prices (see *Strategies*), log them, compare with the target or the normal price, and report what changed since the last session. Also "what can we do with this budget in that break?".
4. **Travel year.** Once or twice a year: which free windows to use, how many trips, the budget split across them, and what to book early. Read the pattern and the open ideas, propose a calendar, save ideas for what is picked.

## The flow (five steps)

1. **Read**: the profile, the open ideas (`alfred_travel_idea list`), upcoming trips (`alfred_travel_trip list` with `status` = `upcoming`), the last years' trips (tags, grades, highlights), the wishlist and the last review note.
2. **Ask** only what is missing for this request, in one short message, with defaults the user can accept. Save lasting answers.
3. **Search**, with a budget: at most a handful of candidates in depth.
   - Stays: `accommodations_search` for the candidate dates and `accommodations_room_search` for a real room price; `kids.md` has what to filter on with children.
   - Flights: web search (Google Flights and similar pages) for the route and dates, from the idea's airports. Cite the page and the day you saw it. Read the flight limit and direct-only from the idea's `effective_profile`, not from memory.
   - Activities: `attractions_search` for things the group can do (the kids' ones too).
   - `seasons.md` for what makes winter and summer trips work, `deals.md` for how to look for promotions honestly and how to report them.
4. **Propose** 3-5 options. For each: why it fits (cite past trips, grades, likes), dates and the days of leave they take, flight time from the home airport, an estimate split into flights, stay, local transport and daily costs, **the source and day of every price**, notes for the people going, and the risks (weather, crowds, peak pricing, flight time over the limit). Compare with the trip budget and the year's money left. Say plainly which one you would pick and why.
5. **Write**, after the user's OK: `alfred_travel_idea add` (title, cities or region, window or season, nights, strategy and targets, travellers picked from the profile, the confirmed budget, the estimate with its breakdown and the day the prices were seen, tags) or `update` / `shortlist` / `drop` (with the reason) for existing ideas; `alfred_travel_idea price` for each price worth keeping; `alfred_travel_link add --idea` for deal pages; then a review note, `alfred_note add` with the title "Travel review" and the day's date, tag `travel-review`: what was asked, what was suggested, what was picked and dropped, and a *Check next time* list (prices to re-check, booking deadlines, tracking to set up).

When the user books, never create the trip yourself from this skill: use alfred-trips, then `alfred_travel_idea book`.

## Strategies

Each idea has a `strategy`; the next deal hunt reads it to know what to look for. In all four you only propose and log; every price has a date and a source.

1. **plan** (default): destination and window chosen, priced once, then shortlisted or dropped.
2. **price_target**: one or a few destinations, flexible dates inside a window, book when the **whole trip** (flights plus stay for the travellers and nights) costs at most the idea's `target_price_eur`. Ask the user to switch on Google Flights price tracking for each route (a route with dates, or "any dates"): it emails them when the price changes, with Google's low, typical or high rating. In a hunt, read those alert emails with narrow Gmail searches (sender and route, snippets only) and log each as a `google_flights_alert` price with the rating in the note; then price a stay on the cheapest flight dates with Booking.com and log a whole-trip price. When `figures.target_met` is true, say so with the dates and both parts, and let the user decide.
3. **budget_first**: the budget (and some traits: beach, kids, flight time, a season) is fixed and the destination is open. Shortlist destinations from taste, season and flight time without searching, then price the top few on the window. Google Flights *Explore* (destinations with prices from the home airport for a window) is the best source: you cannot open it, so ask the user to paste what it shows, or use a web search. Each destination that fits becomes a city on the idea with its price observations; the user picks one, or turns it into a price target.
4. **below_normal**: traits fixed, no price in mind: book when the trip is `target_discount_pct` under its normal price. Alfred reports a normal price only from 5 comparable observations (same parts, nights and month), so until then say "not enough data" instead of calling a price a deal: log prices across several sessions (a few dates across the window for stays in one session gives a spread), or lean on Google's own low, typical, high rating for flights from the first alert.

When a logged price meets an open idea's target, Alfred also sends one reminder with the amount and dates; the session is where you check it and compare it with the rating and the alternatives.

## Rules

- No booking, payment, account creation or email on the user's behalf; say what to book and where.
- Prices are estimates with a day and a source; re-check anything older than a few days before the user acts on it.
- Never invent a deal. A deal is a price with a source, compared with something (normal price, Google's rating, the target).
- Flight time limits and direct-only come from the idea's effective profile. A suggestion over the limit is listed with the limit it breaks, never hidden.
- Respect "no": a dropped idea stays dropped unless the user reopens it.
