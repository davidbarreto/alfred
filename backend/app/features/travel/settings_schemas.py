from pydantic import BaseModel, ValidationInfo, field_validator

from app.features.core.settings.metadata import setting
from app.features.location.cities.schemas import CityRef

# Each one is a travel.* setting with this default (the constant the code used before).
DEFAULT_LEAVE_HOME_LEAD_MIN = 60
DEFAULT_CHECK_IN_OPENS_HOURS = 24
DEFAULT_CHECKLIST_NUDGE_DAYS = 60
DEFAULT_TIGHT_CONNECTION_MIN = 90
DEFAULT_LONG_WAIT_HOURS = 4
DEFAULT_RAIN_MM = 2.0
DEFAULT_HOT_C = 32.0
DEFAULT_COLD_C = 5.0
DEFAULT_WET_PROB = 60
DEFAULT_MIXED_PROB = 30
DEFAULT_WINDY_KMH = 40.0
DEFAULT_SENIOR_AGE = 75
DEFAULT_DAY_EFFORT_LIMIT = 6
DEFAULT_CHARGE_LINK_LEAD_DAYS = 90
DEFAULT_CHARGE_LINK_TAIL_DAYS = 30


class TravelSettingsRead(BaseModel):
    airport_buffer_min: int
    home_to_airport_min: int
    # Where trips start: the Home place's address and city (location.places), never stored here. Trips that have
    # started keep the values they were planned with (the trips' own home columns, written by keep_old_home).
    home_address: str | None = None
    home_city_id: int | None = None
    home_city: CityRef | None = None
    # "<address>, <city>" for the read-only Home row of /settings, and the Home place it links to.
    home: str | None = None
    home_place_id: int | None = None
    max_visits_per_day: int = 4
    visit_duration_min: int = 90
    # Warn about legs with no linked charge when the trip starts within this many days (0 = never).
    unpaid_leg_days: int = 30
    # During a trip, reminders of calendar events that are not part of it are held back.
    snooze_other_events: bool = False
    leave_home_lead_min: int = DEFAULT_LEAVE_HOME_LEAD_MIN
    check_in_opens_hours: int = DEFAULT_CHECK_IN_OPENS_HOURS
    checklist_nudge_days: int = DEFAULT_CHECKLIST_NUDGE_DAYS
    tight_connection_min: int = DEFAULT_TIGHT_CONNECTION_MIN
    long_wait_hours: int = DEFAULT_LONG_WAIT_HOURS
    rain_mm: float = DEFAULT_RAIN_MM
    hot_c: float = DEFAULT_HOT_C
    cold_c: float = DEFAULT_COLD_C
    wet_prob: int = DEFAULT_WET_PROB
    mixed_prob: int = DEFAULT_MIXED_PROB
    windy_kmh: float = DEFAULT_WINDY_KMH
    senior_age: int = DEFAULT_SENIOR_AGE
    day_effort_limit: int = DEFAULT_DAY_EFFORT_LIMIT
    charge_link_lead_days: int = DEFAULT_CHARGE_LINK_LEAD_DAYS
    charge_link_tail_days: int = DEFAULT_CHARGE_LINK_TAIL_DAYS
    # The travel profile (docs/modules/travel.md): defaults every trip idea starts from.
    profile_people: str = ""
    profile_airports: str = ""
    profile_max_flight_hours_kids: int = 0
    profile_max_flight_hours_adults: int = 0
    profile_direct_only: bool = False
    profile_likes: str = ""
    profile_dislikes: str = ""
    profile_notes: str = ""


class TravelSettingsUpdate(BaseModel):
    airport_buffer_min: int | None = setting(
        "At the airport before departure", "With the ride there, gives the leave-home time and its reminder.",
        unit="min", group="Getting to the airport", ge=0, le=600,
    )
    home_to_airport_min: int | None = setting(
        "Ride from home to the airport", "", unit="min", group="Getting to the airport", ge=0, le=600,
    )
    max_visits_per_day: int | None = setting(
        "Visits per day at most", "More than this on one day of a trip is a warning.",
        unit="visits", group="Trip warnings", ge=1, le=20,
    )
    visit_duration_min: int | None = setting(
        "Visit length", "How long a visit's calendar event lasts; two closer than this overlap.",
        unit="min", group="Trip warnings", ge=5, le=720,
    )
    unpaid_leg_days: int | None = setting(
        "Warn about unpaid legs from", "Days before a trip starts. 0 = never.",
        unit="days before", group="Trip warnings", ge=0, le=365,
    )
    leave_home_lead_min: int | None = setting(
        "Time to leave reminder", "How long before the leave-home time it is sent.",
        unit="min before", group="Getting to the airport", ge=0, le=600,
    )
    check_in_opens_hours: int | None = setting(
        "Online check-in opens", "Before a flight; the check-in reminder is sent from then.",
        unit="hours before", group="Getting to the airport", ge=1, le=168,
    )
    tight_connection_min: int | None = setting(
        "Tight connection under", "A connection shorter than this is a warning.",
        unit="min", group="Trip warnings", ge=0, le=600,
    )
    long_wait_hours: int | None = setting(
        "Long wait before check-in over", "Arriving this long before a stay's check-in is a warning.",
        unit="hours", group="Trip warnings", ge=0, le=24,
    )
    checklist_nudge_days: int | None = setting(
        "Checklist reminder from", "Days before a trip, a checklist not generated yet is a warning.",
        unit="days before", group="Trip warnings", ge=0, le=365,
    )
    snooze_other_events: bool | None = setting(
        "Snooze other events during a trip",
        "Hold back reminders of calendar events that are not part of the trip while it runs.",
        group="Reminders",
    )
    rain_mm: float | None = setting(
        "Rain day from", "A trip day with at least this much precipitation counts as rainy.",
        unit="mm", group="Weather", step=0.1, ge=0, le=100,
    )
    wet_prob: int | None = setting(
        "Wet day from", "A forecast day whose rain probability is above this is labelled wet.",
        unit="%", group="Weather", ge=0, le=100,
    )
    mixed_prob: int | None = setting(
        "Mixed day from", "A forecast day whose rain probability is above this (and not wet) is labelled mixed.",
        unit="%", group="Weather", ge=0, le=100,
    )
    windy_kmh: float | None = setting(
        "Windy day from", "A trip day with a top wind speed above this is marked windy.",
        unit="km/h", group="Weather", step=1, ge=0, le=200,
    )
    hot_c: float | None = setting(
        "Hot day from", "A trip day with a high of at least this warns heat-sensitive travellers, young children and seniors about outdoor visits.",
        unit="°C", group="Weather", step=0.5, ge=-50, le=60,
    )
    cold_c: float | None = setting(
        "Cold day under", "A trip day whose feels-like high (the high when unknown) is below this warns young children and seniors about outdoor visits.",
        unit="°C", group="Weather", step=0.5, ge=-50, le=60,
    )
    senior_age: int | None = setting(
        "Senior from age", "Travellers this age or older count as seniors in the suitability warnings (effort, heat, cold).",
        unit="years", group="Trip warnings", ge=30, le=120,
    )
    day_effort_limit: int | None = setting(
        "Effort points per day at most", "Visits count low 1, medium 2, high 3; more than this on one day is a warning. "
        "Two points less when someone has limited walking or is under 6.",
        unit="points", group="Trip warnings", ge=1, le=50,
    )
    charge_link_lead_days: int | None = setting(
        "Tagged charges from", "Charges with the trip's tags count from this long before the trip (prepaid bookings).",
        unit="days before", group="Charges", ge=0, le=730,
    )
    charge_link_tail_days: int | None = setting(
        "Tagged charges until", "…and until this long after it.",
        unit="days after", group="Charges", ge=0, le=365,
    )
    profile_people: str | None = setting(
        "People who may travel", "One per line: relation and birth year (partner 1985, child 2019). Each trip picks from them; ages are computed.",
        widget="longtext", group="Travel profile", max_length=2000,
    )
    profile_airports: str | None = setting(
        "Departure airports", "IATA codes in order of preference, comma separated (LIS, OPO).",
        widget="text", group="Travel profile", max_length=100,
    )
    profile_max_flight_hours_kids: int | None = setting(
        "Longest flight with kids", "Hours. 0 = no limit.", unit="hours", group="Travel profile", ge=0, le=30,
    )
    profile_max_flight_hours_adults: int | None = setting(
        "Longest flight without kids", "Hours. 0 = no limit.", unit="hours", group="Travel profile", ge=0, le=30,
    )
    profile_direct_only: bool | None = setting(
        "Direct flights only", "Skip itineraries with a layover.", group="Travel profile",
    )
    profile_likes: str | None = setting(
        "Likes", "One per line (beach with shade, old towns).", widget="longtext", group="Travel profile", max_length=2000,
    )
    profile_dislikes: str | None = setting(
        "Dislikes", "One per line (no long drives with kids).", widget="longtext", group="Travel profile", max_length=2000,
    )
    profile_notes: str | None = setting(
        "Other notes", "Kids' needs, loyalty programmes, passport validity.",
        widget="longtext", group="Travel profile", max_length=4000,
    )
    # Read-only: the Home place's address and city. Sending it (or the two fields it replaced) is refused, so an old
    # client fails loudly instead of being ignored.
    home: str | None = setting(
        "Home", "Where trips start and the home → airport directions begin: the Home place's address and city.",
        widget="readonly", href="/places/home", group="Home",
    )
    home_address: str | None = None
    home_city_id: int | None = None

    @field_validator("home", "home_address", "home_city_id", mode="before")
    @classmethod
    def _home_moved(cls, value: object, info: ValidationInfo) -> object:
        raise ValueError(
            f"{info.field_name} moved to the Home place: change its address or city with PATCH /location/places/{{id}} "
            "(find Home with GET /location/places?kind=home) or on the portal's Places page"
        )
