# Looking for deals, honestly

Load for a deal hunt, a price check, or any "is this a good price?".

## How to look

- **Flexible dates first.** Compare the cheapest days inside the window; shifting one or two days often changes the fare a lot. Search a few departure days and a few trip lengths, not one.
- **Nearby airports.** Check the other airports in the profile, and the cost of getting there.
- **Package or separate.** Price flights and stay separately and compare them with a package when one exists; say which is cheaper and what the package takes away (cancellation, baggage).
- **Shoulder dates and midweek.** Say which days you priced.
- **Stays**: the real room price for the real dates and group from `accommodations_room_search`, with the cancellation terms. A low "from" price on the listing is not the room price.
- **What is included.** Baggage, breakfast, taxes and fees, cancellation. Put it in the price's `note` so two prices can be compared.
- **Google Flights tracking.** Tell the user which routes of a shortlisted idea to track (a route with dates, or any dates). Its emails come with Google's low, typical or high rating; read them with a narrow Gmail search (sender and route, snippets only), log the price as `google_flights_alert`, and put the rating in the note. That rating rests on far more data than Alfred's own, so show it next to Alfred's normal price and say which one you rely on.
- **Deal sites** that list cheap flights from the home airport can be searched on the web; treat them as leads, and confirm the price on the airline's or a search page before reporting it.

## How to report

Every deal in the reply has: the price and what it covers, the dates, the **source and the day you saw it**, a link, what is included, and what it is compared with (Alfred's normal price with its number of observations, Google's rating, or the target). Log it with `alfred_travel_idea price` when the user agrees: parts in `flights_eur`, `stay_eur`, `other_eur`, the dates, the source (`google_flights_alert`, `booking`, `web`, `user`) and the url.

## What never to claim

- A live price as guaranteed: prices move; say the day you saw it and re-check before the user acts.
- A deal without a source, or without a comparison.
- A normal price from fewer than five comparable observations: Alfred gives none, so you give none; say how many observations exist.
- An error fare as a plan: mention it as luck, never build a trip on one.
- That something was booked, held or reserved: you do none of that.
