"""What the prices seen for an idea say, computed by fixed rules (never by the LLM): the lowest, the latest, the
normal price and whether a target is met. Pure functions over plain values."""
import statistics
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

_CENT = Decimal("0.01")
# Fewer observations than this and a "normal" price is not a price, so none is reported.
MIN_BASELINE = 5


@dataclass(frozen=True)
class Observation:
    id: int
    observed_on: date
    depart_date: date | None
    return_date: date | None
    city_id: int | None
    total: Decimal
    # Which parts the price covers (flights, stay, other): a flight-only price is never compared with a whole trip.
    parts: tuple[bool, bool, bool]
    source: str


@dataclass(frozen=True)
class Figures:
    count: int
    lowest: Observation | None
    latest: Observation | None
    normal: Decimal | None
    normal_count: int
    normal_enough: bool
    latest_vs_normal_pct: Decimal | None
    target_met: bool | None
    notes: list[str]


def nights_of(obs: Observation) -> int | None:
    if obs.depart_date is None or obs.return_date is None:
        return None
    return (obs.return_date - obs.depart_date).days


def _baseline_key(obs: Observation) -> tuple:
    """Prices are comparable when they cover the same parts, the same number of nights and the same month."""
    month = (obs.depart_date.year, obs.depart_date.month) if obs.depart_date else None
    return obs.parts, nights_of(obs), month[1] if month else None


def compute_figures(
    observations: list[Observation], target_price: Decimal | None, target_discount_pct: int | None
) -> Figures:
    if not observations:
        notes = ["No price observed yet."]
        return Figures(0, None, None, None, 0, False, None, None if target_price is None and target_discount_pct is None else False, notes)
    ordered = sorted(observations, key=lambda o: (o.observed_on, o.id))
    latest = ordered[-1]
    lowest = min(ordered, key=lambda o: (o.total, o.observed_on, o.id))
    group = [o for o in ordered if _baseline_key(o) == _baseline_key(latest)]
    notes: list[str] = []
    normal = vs_normal = None
    enough = len(group) >= MIN_BASELINE
    if enough:
        normal = Decimal(str(statistics.median(o.total for o in group))).quantize(_CENT)
        if normal > 0:
            vs_normal = ((latest.total - normal) / normal * 100).quantize(Decimal("0.1"))
    else:
        notes.append(
            f"Not enough data for a normal price: {len(group)} comparable observation(s), {MIN_BASELINE} needed "
            "(same parts, nights and month)."
        )

    met: list[bool] = []
    if target_price is not None:
        met.append(latest.total <= target_price)
    if target_discount_pct is not None:
        if normal is None:
            notes.append("The discount target cannot be checked until a normal price exists.")
        else:
            met.append(latest.total <= normal * (Decimal(100) - target_discount_pct) / 100)
    target_met = any(met) if met else (None if target_price is None and target_discount_pct is None else False)
    return Figures(len(ordered), lowest, latest, normal, len(group), enough, vs_normal, target_met, notes)
