# Metrics module

Personal measurement log (`metrics` schema).

## Data model

- **Series** (`metrics.series`) = the thing measured (`commute-work`), with a kind: `duration` (start/stop), `value` (one number), `count` (one event). Names are lowercase slugs. Created automatically on first `/mstart` or `/mlog`.
- **Entries** (`metrics.entries`): `started_at`, `ended_at`, `value`, `status` (`open`/`closed`/`discarded`), `source` (`telegram`/`shortcut`/`portal`/`mcp`), start/stop coordinates, `context` JSON (`{start: weather, end: weather}`). Duration is **derived** (`ended_at - started_at`), never stored. Weekday/hour are derived at query time in the configured timezone.
- **Tags** (`metrics.tags` + `entries_tags`, ORM class `MetricTag`) are the options compared inside a series (`bus`, `metro`).
- **No cascades**: every FK is `RESTRICT`. Entries are discarded, series archived or merged; deleting a series with entries is a 409 unless `DELETE /metrics/series/{name}?force=true`, which hard-deletes the entries (and their tag links) first, then the series. The portal's "Delete series" button (edit panel) always uses `force` after a confirm.

## Start / stop rules

`stop` closes the latest open entry; a new `start` discards a still-open one; open entries older than 6 h are stale, and a stop that would make an entry last over 6 h is a 409 (backdate with `--ago`, or discard).

## Weather

A best-effort snapshot (`ConditionsProvider.get_current_conditions`, 4 s timeout) that never blocks a start/stop. With device coordinates it is marked `location_source: device`; without them it uses the weather place setting (`/settings#weather`: a chosen location or city, else the Home location's coordinates) and is marked with that source (`location`, `city` or `home`); with no weather place there is no snapshot.

## Entry points

- Telegram/MCP commands `/mstart`, `/mstop`, `/mlog`, `/mopen`, `/mhistory`, `/mdiscard` (MCP tool `alfred_metric`).
- `POST /metrics/quick/{start,stop,log}`; the entry `source` is taken from `X-Alfred-Client`: `shortcut`, `web` -> portal, otherwise `mcp`.
- **Natural language** (typed or Telegram voice, like tasks): intents `metric.start`, `metric.stop`, `metric.log`, `metric.open` in `intent_examples.py`, with arg extraction schemas (`MetricStartArgs`, ...) in `extraction_service.py` whose field names match the handler's argument keys (`series`, `tags`, `ago`, `value`). Misrouted phrases are fixed by adding examples, not resolver logic ([../assistant-layer.md](../assistant-layer.md#natural-language-intents)).

## Stats

`GET /metrics/series/{name}/stats?tag=&days=&from_date=&to_date=`: median/p90/mean/min/max over closed entries, broken down by tag, local hour, weekday and weather (rain = at least 0.1 mm in the start snapshot), plus a 30-day vs previous-30-day trend (always relative to now, whatever the window).

**Window**: `days` is a rolling window back from now; `from_date`/`to_date` are local days, both inclusive (from local midnight to the local midnight after `to_date`), and win over `days`. Either end may be left open; `from_date` after `to_date` is a 422.

- Groups under 5 samples are flagged `low_confidence` and never ranked as "best" (needs two confident groups).
- Closed durations over 6 h are excluded and reported as `excluded_over_cap`.
- Count series only get `n`.

## Daily chart

`GET /metrics/series/{name}/daily?tag=&days=&from_date=&to_date=` (same window): closed entries grouped by local calendar day, as `{date, n, total, mean}` (total/mean are null for count series). The portal charts it for `value` series (line, toggle daily average / daily total, remembered in localStorage; days without a measurement are gaps) and `count` series (bars with a Day / Week / Month / Year / Weekday select, remembered in localStorage; the portal adds the daily counts up into Monday-based weeks, months and years, zero-filling periods without events across the window (or from the first event), never past today, and into totals per weekday, Monday first). Timers have no chart.

## Portal

`/metrics`, `/metrics/{name}`: series cards, start/stop/log buttons, window chips on the series page (All time, last 30/90 days, this/last month, quarter and year: `?window=last-quarter`) plus a custom range (`?from=&to=`, which wins over a preset; the stats, breakdowns and chart follow it, the history list does not), (the browser's geolocation is sent when allowed so the weather matches where you are), stats, the daily chart and breakdowns, paginated history, manual entry, discard. Writes go through `POST /metrics/{series,quick/{action},entries,entries/{id}/discard}` which proxy to the backend and relay its error message. The scoped Shortcut token is a later phase.
