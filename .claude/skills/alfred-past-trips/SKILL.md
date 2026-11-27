---
name: alfred-past-trips
description: Register past trips in Alfred from a hint ("Rome around May 2023") or a pasted list of past Booking.com or Airbnb stays: search the user's email, calendar and finance history around that date, draft the trip, legs, stays and visits, confirm, then save it with Alfred's travel tools and link the charges that exist.
---

# Registering past trips with Alfred

Use when the user wants to add a trip that already happened. The user gives **hints**, one per trip: where and roughly when ("Rome, spring 2023", "the coast with the kids, around August 2022"), sometimes with extra details they remember, or a **list of past stays** (see below) that you turn into hints. You find the details. You never search their whole mailbox or history for trips on your own: every search is narrowed to one hint's place and dates.

## Starting from a list of past stays

The preferred start for a backlog of trips. The user pastes, screenshots or attaches their reservation history from a booking site: Booking.com (*Trips*, past bookings, or the personal data export from the account's privacy settings), Airbnb (*Trips*, or its data export) or similar. You can't fetch these yourself: the Booking.com tools search what can be booked now, not the user's reservations.

1. **Read every stay** from it: property, city and country, check-in and check-out dates, booking number, and price when shown. Skip cancelled bookings.
2. **Group stays into trips**: stays that follow each other with at most a day or two between them, away from the home city, are one trip; a stay on its own is a trip by itself (a weekend away). Each group becomes a hint whose dates are already known.
3. **Leave out what is already in Alfred**: `alfred_travel_trip list` with `status` = `all` and the group's dates; a group overlapping a trip is a "complete this trip" item, and a stay already in that trip (same hotel and dates) is not added again.
4. **Show the list of candidate trips** (dates, cities, number of stays, already in Alfred or not) and let the user pick the order, or drop the ones that aren't trips (a work hotel, a booking for someone else). Then run the flow below on one candidate at a time, oldest or the user's pick first. The stays from the list are facts (step 2 then looks only for legs, visits, check-in times and charges); the booking site's check-in and check-out *times* are usually the property's policy, so prefer the confirmation email's when it has one.

Alfred stores, you research. Data model and field rules: `docs/modules/travel.md`. Alfred's records stay exact: a stay has a hotel and check-in/check-out times, a leg has departure and arrival times and both zones. When a value is unknown, ask; use the defaults below only when nobody knows, and say so.

## Flow (one trip at a time)

1. **Is it already there?** `alfred_travel_trip list` with `status` = `all` (and `q` or `city`/`country` from the hint). A trip overlapping the hint's dates means completing that trip (add what is missing), not creating a second one. Read the most recent past trip with `get` too: copy its naming and tagging pattern (see Conventions).
2. **Find the dates and the facts**, narrowest source first, each searched only around the hint:
   - **Email** (Gmail tools): search with the destination and the booking words, bounded by `after:`/`before:` from about 4 months before the hinted date (bookings are made early) to 2 weeks after it. Useful queries: the city or airport name with `booking`, `reservation`, `confirmation`, `itinerary`, `boarding pass`, `check-in`; senders such as airlines, Booking.com, Airbnb, hotel chains, train and bus companies, car rental, ticket and restaurant platforms. Open only the threads that match and take the fields: carrier and flight or train number, airports or stations with codes, local departure and arrival times, booking reference, seat, hotel name and address, check-in and check-out dates and times, booking number, tickets (place, date, time). Don't copy email text into Alfred beyond those fields.
   - **Calendar**: `alfred_event list` with `start`/`end` around the dates. Alfred only holds what was synced, so older periods are often empty; that is not a sign the trip didn't happen.
   - **Charges**: `alfred_finance transaction_list` with `from_date`/`to_date` over the trip days, and again over the booking window when the email gave a booking date. The merchant and town are in `bank_description` (an airline, a hotel and its town, as the bank wrote them). A suffix like `(00002/8)` is one instalment of a purchase split into several payments: the rows share an `installment_plan_id`, and each one is linked. History is patchy (some older months only have card instalment rows, or a placeholder row with a note saying the original purchase was not found), so there is no cut-off date: search, link what exists, and say when nothing is there. Charges in the trip days at restaurants, museums, parks and shops are candidate **visits**.
   - **What only the user can see**: Google Maps Timeline, photos, Booking.com or Airbnb account history. When dates or places are still missing, ask the user to look there and paste what they find (you can't read them). The Booking.com tools search properties, not the user's past reservations: use them at most to find a hotel's address.
3. **Draft and confirm.** Show one compact draft and wait for an OK before writing anything:
   - Trip: name, dates, travelers, tags, finance tags.
   - Legs, in order (mode, from → to, local times with zones, carrier and number, booking ref, seat).
   - Stays (hotel, city and country, check-in and check-out, booking ref).
   - Visits (place, city, kind, date and time when known).
   - Transactions to link, each next to the leg, stay or visit it pays for.
   - For every line, the source (email, calendar, charge, the user), and a short list of what is assumed or missing.
4. **Save**, in this order, after the OK:
   1. `alfred_travel_trip add` (`start`, `end`, `travelers`, `tags`, `finance_tags`).
   2. `alfred_travel_leg add` for each leg (`trip_id`, both zones).
   3. `alfred_travel_stay add` with `hotel` + `city` + `country` (an existing hotel with that name in that city is reused) and `trip`.
   4. `alfred_travel_visit add` with `status` = `visited`, `kind`, `city` and `country`, `trip`, and `date`/`time` when known.
   5. `link` each transaction to its leg, stay or visit (`transaction_id`). Transfers can't be linked: skip them, and don't link a currency top-up as a cost.
   6. `alfred_travel_trip apply_tags` when the trip days have any expenses (it stamps the finance tags on every expense dated within the trip).
5. **Check and report.** `alfred_travel_trip get` with `all_visits` = `true`: fix what its `warnings` point at (a night with no stay, no leg back home), or list it for the user. Then report in a few lines: what was saved, the cost found, every assumption, and what is still missing. Offer to grade the stays and visits now (`alfred_travel_trip recap` lists them under `to_complete`).

When the user gives several hints at once, research and confirm them one by one, so a mistake in one draft doesn't spread.

## Conventions

- **Copy the existing trips' pattern** (step 1) for the trip name, `tags` and `finance_tags`, instead of inventing a new one. Tags are lowercase; they usually include the year, the season or occasion, the country, the cities and `travel`, plus who went (such as `family`) when it applies.
- **Travelers**: ask who went when the bookings don't show it; the field is free text (ages and relations, never names unless the user writes them).
- **Times when nobody knows them**: hotel check-in 15:00 and check-out 11:00 local (what the existing stays use). For a leg, ask; if the user can't say either, use a plausible time and write `Times approximate` in the leg's `notes`. Times are local wall times, each read in its own IANA zone (`Europe/Lisbon`, `Europe/Paris`, ...).
- **Home**: trips start and end at home. The first leg leaves from the home city's airport or station (or home by car), the last one comes back.
- **Road trips**: one `car` leg per drive between cities when the user remembers the order; otherwise ask whether to add the drives.
- **Places**: give `city` and `country` with every new hotel or visit place, so it lands in the right city, not the home city. Pick the place `kind` that fits (restaurant, cafe, museum, park, ...); a hotel is a stay, never a visit.
- **Nothing without the OK**: no trip, leg, stay, visit or link is written before the user confirms the draft, and nothing outside the trip (calendar events, tasks, emails) is created at all.
