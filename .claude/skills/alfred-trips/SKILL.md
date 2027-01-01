---
name: alfred-trips
description: Register a trip in Alfred, past or upcoming, from a hint ("Rome around May 2023", "the Seville weekend I just booked") or a pasted list of Booking.com or Airbnb stays. Gathers the facts cheaply (the user's paste first, then narrow email, calendar and finance searches), drafts the trip, legs, stays and visits, confirms, saves them with Alfred's travel tools, links the charges and, for an upcoming trip, skips the clashing recurring events.
---

# Registering trips with Alfred

Use when the user wants to add a trip to Alfred: one that **already happened** (often half-forgotten) or an **upcoming** one (just booked). The user gives a **hint** per trip: where and roughly when, sometimes with details they remember, or a **list of stays** from a booking site (see below) that you turn into hints. You find the rest. You never search their whole mailbox or history for trips on your own: every search is narrowed to one hint's place and dates.

**First, settle which kind it is.** A trip whose end date is before today is *past*; otherwise it is *upcoming*. When the hint doesn't make it clear, ask. The flow is the same for both; the steps marked **Past** or **Upcoming** apply only to that kind.

Looking for where to go, or for prices and deals, is not this skill: that is alfred-travel-advisor, which saves trip ideas; when the user books one, register the trip here and then mark the idea booked (`alfred_travel_idea book <idea> <trip>`).

Alfred stores, you research. Data model and field rules: `docs/modules/travel.md`. Alfred's records stay exact: a stay has a hotel and check-in/check-out times, a leg has departure and arrival times and both zones. When a value is unknown, ask; use the defaults below only when nobody knows, and say so.

## Keep it cheap

Everything you read stays in the conversation and is processed again on every later turn, so one big read early makes the whole session expensive. Booking-site emails are the worst case: a single Booking.com confirmation can be 100k+ characters of HTML for about ten useful facts.

- **Ask before you search.** The user can copy the booking's details (the *Trips* page or the confirmation's text) in seconds; that is a few hundred tokens, not tens of thousands.
- **Search by snippet, open on purpose.** Gmail search results (subject, sender, snippet) are cheap: use them to *inventory* what exists. Open a message only to get a fact that is still missing, at most one message per fact, and prefer the small ones (a receipt, a host's message, an airline's itinerary) over a booking site's confirmation. **Never open a Booking.com or Airbnb confirmation email**: ask the user to paste it instead.
- **Find a charge by amount, not by listing.** `alfred_finance transaction_list` with `amount` (exact, sign ignored, in EUR unless `currency` is given) or `min_amount`/`max_amount`, plus a date range; `search` matches the bank's raw text (merchant and town). List a whole period only to look for visits on a past trip.
- **Don't list the calendar to find clashes**: `alfred_travel_trip other_events` returns just the events that fall inside the trip.

## Starting from a list of stays

The preferred start for a backlog of past trips, and the cheapest one for an upcoming trip. The user pastes, screenshots or attaches their reservations from a booking site: Booking.com (*Trips*, past or upcoming bookings, or the personal data export from the account's privacy settings), Airbnb (*Trips*, or its data export) or similar. You can't fetch these yourself: the Booking.com tools search what can be booked now, not the user's reservations.

1. **Read every stay** from it: property, city and country, check-in and check-out dates, booking number, and price when shown. Skip cancelled bookings.
2. **Group stays into trips**: stays that follow each other with at most a day or two between them, away from the home city, are one trip; a stay on its own is a trip by itself (a weekend away). Each group becomes a hint whose dates are already known.
3. **Leave out what is already in Alfred**: `alfred_travel_trip list` with `status` = `all` and the group's dates; a group overlapping a trip is a "complete this trip" item, and a stay already in that trip (same hotel and dates) is not added again.
4. **Show the list of candidate trips** (dates, cities, number of stays, past or upcoming, already in Alfred or not) and let the user pick the order, or drop the ones that aren't trips (a work hotel, a booking for someone else). Then run the flow below on one candidate at a time. The stays from the list are facts (step 2 then looks only for legs, visits, check-in times and charges); the booking site's check-in and check-out *times* are usually the property's policy, which is what an upcoming stay should use unless the host confirmed other times.

## Flow (one trip at a time)

1. **Is it already there?** `alfred_travel_trip list` with `status` = `all` (and `q` or `city`/`country` from the hint). A trip overlapping the hint's dates means completing that trip (add what is missing), not creating a second one. Read the most recent trip with `get` too: copy its naming and tagging pattern (see Conventions).
2. **Gather the facts**, cheapest source first, each searched only around the hint:
   1. **What the user has.** **Upcoming**: before any search, ask the user to paste the booking details (stay, flights or trains, car rental, tickets) or to say there's nothing to paste. **Past**: use what came with the hint; ask for a paste only when the user mentions a booking they can still open.
   2. **Calendar**: `alfred_event list` with `start`/`end` around the dates; a trip often has a calendar event already (the flight, "Seville weekend"). Alfred only holds what was synced, so older periods are often empty; that is not a sign the trip didn't happen.
   3. **Email** (Gmail tools), as an inventory first: search with the destination and the booking words, bounded by `after:`/`before:` (**Past**: from about 4 months before the hinted date, since bookings are made early, to 2 weeks after it; **Upcoming**: from about 6 months back to today). Useful queries: the city or airport name with `booking`, `reservation`, `confirmation`, `itinerary`, `boarding pass`, `check-in`; senders such as airlines, Booking.com, Airbnb, hotel chains, train and bus companies, car rental, ticket and restaurant platforms. Read the subjects and snippets, list what they show (this is where the forgotten restaurant booking or museum ticket turns up), then open only the messages a missing fact needs, following *Keep it cheap*. Take the fields: carrier and flight or train number, airports or stations with codes, local departure and arrival times, booking reference, seat, hotel name and address, check-in and check-out dates and times, booking number, tickets (place, date, time). Don't copy email text into Alfred beyond those fields.
   4. **Charges**: `alfred_finance transaction_list`. When an amount is known (from the paste or an email), look it up by `amount` and a date range from the booking date. **Past**: also list the trip days (`from_date`/`to_date`) for candidate visits: charges at restaurants, museums, parks and shops. **Upcoming**: only what was paid in advance (a deposit, flights, a prepaid stay) exists yet; a stay paid at the property has no charge until after the trip. The merchant and town are in `bank_description`. A suffix like `(00002/8)` is one instalment of a purchase split into several payments: the rows share an `installment_plan_id`, and each one is linked. History is patchy (some older months only have card instalment rows, or a placeholder row with a note saying the original purchase was not found), so there is no cut-off date: search, link what exists, and say when nothing is there.
   5. **What only the user can see**: Google Maps Timeline, photos, booking-site account history. When dates or places are still missing, ask the user to look there and paste what they find (you can't read them). The Booking.com tools search properties, not the user's reservations: use them at most to find a hotel's address or its check-in policy.
3. **Upcoming: find the clashes.** Once the dates are known, `alfred_travel_trip other_events` with the trip (after the trip is saved) or, before that, `alfred_event list` over just the away days. List the recurring events that fall on away days (courses, school pick-ups, classes, gym) and the one-off events, for the draft. Ask about the travel days themselves: an event on the departure day may still happen before leaving.
4. **Draft and confirm.** Show one compact draft and wait for an OK before writing anything:
   - Trip: name, dates, travelers, tags, finance tags.
   - Legs, in order (mode, from → to, local times with zones, carrier and number, booking ref, seat).
   - Stays (hotel, city and country, check-in and check-out, booking ref).
   - Visits: **Past**: `visited` (place, city, kind, date and time when known). **Upcoming**: `planned`, only those the user booked or asked for (a reserved dinner, a ticket).
   - Transactions to link, each next to the leg, stay or visit it pays for; **Upcoming**: also what is still to be paid and when (at the property, on arrival).
   - **Upcoming**: the recurring occurrences to skip (event and date) and the one-off events left for the user to handle.
   - For every line, the source (paste, email, calendar, charge, the user), and a short list of what is assumed or missing.
5. **Save**, in this order, after the OK:
   1. `alfred_travel_trip add` (`start`, `end`, `travelers`, `tags`, `finance_tags`).
   2. `alfred_travel_leg add` for each leg (`trip_id`, both zones).
   3. `alfred_travel_stay add` with `hotel` + `city` + `country` (an existing hotel with that name in that city is reused) and `trip`.
   - A concert or show ticket already recorded with `alfred_show` has its visit (`alfred_show list` with `status` = `booked` over the trip days): put that `visit_id` on the trip with `alfred_travel_visit update --trip`, never add a second visit.
   4. `alfred_travel_visit add` with `status` (`visited` for a past trip, `planned` for an upcoming one), `kind`, `city` and `country`, `trip`, and `date`/`time` when known.
   5. `link` each transaction to its leg, stay or visit (`transaction_id`). Transfers can't be linked: skip them, and don't link a currency top-up as a cost.
   6. Trip tags, only where you are sure: `alfred_travel_trip apply_tags <trip id> --ids <ids>` for charges that are clearly trip expenses (in the trip country's currency, or linked; linking already tags them). Never guess: add `trip-review` with `alfred_finance transaction_tag --add trip-review` to every charge in the trip dates you are not sure of (an airport ride, fuel or cash on a departure day, a home-currency shop), and tell the user to settle them in the portal's *Apply trip tags*, where they tick, untick and pick each charge's city.
   7. **Upcoming**: `alfred_travel_trip other_events` with the new trip id to confirm the list, then `alfred_event skip` (event id, date) for each confirmed occurrence. Leave one-off events alone unless the user asks to move or delete them.
6. **Check and report.** `alfred_travel_trip get` (**Past**: with `all_visits` = `true`): fix what its `warnings` point at (a night with no stay, no leg back home), or list it for the user. Then report in a few lines: what was saved, the cost found, the occurrences skipped, every assumption, and what is still missing. **Past**: offer to grade the stays and visits now (`alfred_travel_trip recap` lists them under `to_complete`). **Upcoming**: say which charges to link after the next bank import (the stay paid at the property, for example) and that a later run of this skill on the same trip completes it.

When the user gives several hints at once, research and confirm them one by one, so a mistake in one draft doesn't spread.

## Conventions

- **Trip name**: copy the existing trips' pattern (step 1): the destination, then the occasion or season, then the year (`Rome Winter 2027`, `Madrid Concert 2027`).
- **Trip tags** (`tags`), all lowercase, one each of:
  - the **year** the trip starts (`2027`); a trip over New Year carries both years;
  - the **season** of the start date: `winter` (Dec–Feb), `spring` (Mar–May), `summer` (Jun–Aug), `autumn` (Sep–Nov);
  - every **country** and every **city** stayed in, by their full name in Alfred, lowercase and without accents (`sao paulo`, `leon`, `united kingdom`, never an abbreviation such as `uk`), the same tags Alfred puts on their charges; plus the **region** when the trip is named after one (`algarve`);
  - **who went**: `family` when kids come; `couple` for the two partners alone; `friends` for a trip with friends; on a solo trip, the owner's first name, lowercase (as it appears in the travelers field; ask when unsure); ask when it is neither;
  - `school holidays` when any day of the trip falls in August or September;
  - the **occasion**, when there is one: `concert`, `christmas`, `christmas markets`, `birthday`, `ski`, `visa`, `work`, ...; and `road trip` when the trip drives between several cities;
  - always `travel`.
  Never invent a one-off tag for the trip itself (no `algarve-dec-2027`): the trip is its own record.
- **Where a charge happened** is not a finance tag: Alfred gives each expense exactly one city and its country, from what it is linked to (a leg's destination, a stay's or visit's city) or the stay of its day. A charge on a moving day, or linked to two cities, gets `trip-review`: link it to its leg, stay or visit when you know, otherwise leave it for the user to pick the city in *Apply trip tags*.
- **Finance tags** (`finance_tags`) are stamped on every expense dated within the trip, so they hold only what is true of the whole trip: the year, season, country (one-country trips only), who went, `school holidays`, occasion, `road trip`, region and `travel`. Leave out the cities (a stay stamps its own city's name on the expenses of its days already), attractions or sights tagged on the trip (`legoland`, `disneyland`), and, when the trip crosses more than one country, the countries too. A one-country, one-city trip: `2027, winter, italy, family, travel`.
- **Travelers**: ask who went (or is going) when the bookings don't show it; the field is free text (ages and relations, never names unless the user writes them).
- **Times when nobody knows them**: hotel check-in 15:00 and check-out 11:00 local (what the existing stays use); for an upcoming stay, prefer the property's published check-in policy over these defaults. For a leg, ask; if the user can't say either, use a plausible time and write `Times approximate` in the leg's `notes`. Times are local wall times, each read in its own IANA zone (`Europe/Lisbon`, `Europe/Paris`, ...).
- **Home**: trips start and end at home. The first leg leaves from the home city's airport or station (or home by car), the last one comes back.
- **Road trips**: one `car` leg per drive between cities when the user remembers (or plans) the order; otherwise ask whether to add the drives.
- **Places**: give `city` and `country` with every new hotel or visit place, so it lands in the right city, not the home city. Pick the place `kind` that fits (restaurant, cafe, museum, park, ...); a hotel is a stay, never a visit.
- **City names**: a city is the name people recognise, not the smallest place on the address. When the stay is in a village or small town known mostly by its area, use the well-known region instead (a quinta in Mesão Frio or Baião goes in `Douro`, a villa near Lagos may go in `Algarve`), and reuse that city on later trips to the same area rather than adding the village. Check `alfred_travel_trip list` with `city` (or the Places cities) for an existing one first, and when unsure between the town and the region, ask.
- **Nothing without the OK**: no trip, leg, stay, visit, link or skipped occurrence is written before the user confirms the draft. Outside the trip, the only change ever made is skipping the confirmed recurring occurrences of an upcoming trip; no other calendar event, task or email is created, changed or sent.
