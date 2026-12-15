"""Enum value sets for the travel module, defined once and shared by Pydantic, CHECK constraints and MCP descriptions."""
from typing import Literal, TypeAlias

LEG_MODES = ("flight", "train", "bus", "ferry", "car", "other")
LegMode: TypeAlias = Literal["flight", "train", "bus", "ferry", "car", "other"]

VISIT_STATUSES = ("planned", "visited", "missed")
VisitStatus: TypeAlias = Literal["planned", "visited", "missed"]

# A place's travel status (docs/modules/places.md): visited wins over planned.
PlaceStatus: TypeAlias = Literal["visited", "planned"]
# A city's, best first: the home city, a past home (Places lived), something visited, something ahead, only a leg end,
# only links.
CITY_STATUSES = ("home", "lived", "visited", "planned", "passed", "none")
CityStatus: TypeAlias = Literal["home", "lived", "visited", "planned", "passed", "none"]
# The Cities and Countries filter: each choice and the statuses it shows.
CITY_STATUS_GROUPS: dict[str, frozenset[str]] = {
    "visited": frozenset({"home", "lived", "visited"}), "planned": frozenset({"planned"}), "passed": frozenset({"passed"}),
}
CityStatusFilter: TypeAlias = Literal["visited", "planned", "passed", "all"]

# What a traveller needs from a place (docs/modules/travel.md); the order here is the order they are stored and shown in.
TRAVELER_NEEDS = ("wheelchair", "stroller", "limited_walking", "no_stairs", "heat_sensitive", "no_heights")
TravelerNeed: TypeAlias = Literal["wheelchair", "stroller", "limited_walking", "no_stairs", "heat_sensitive", "no_heights"]

WEB_LINK_KINDS = ("website", "instagram", "tiktok", "video", "article", "map", "booking", "other")
WebLinkKind: TypeAlias = Literal["website", "instagram", "tiktok", "video", "article", "map", "booking", "other"]

# Trip ideas (docs/modules/travel.md): where an idea is in its life, how the user is arriving at a trip, who recorded it
# and where a price came from.
IDEA_STATUSES = ("idea", "shortlisted", "booked", "dropped")
IdeaStatus: TypeAlias = Literal["idea", "shortlisted", "booked", "dropped"]
# What `update` may set: booking goes through `book`, which needs the trip.
IdeaStatusUpdate: TypeAlias = Literal["idea", "shortlisted", "dropped"]
IDEA_STRATEGIES = ("plan", "price_target", "budget_first", "below_normal")
IdeaStrategy: TypeAlias = Literal["plan", "price_target", "budget_first", "below_normal"]
IDEA_SOURCES = ("advisor", "user")
IdeaSource: TypeAlias = Literal["advisor", "user"]
IDEA_SEASONS = ("winter", "spring", "summer", "autumn")
IdeaSeason: TypeAlias = Literal["winter", "spring", "summer", "autumn"]
PRICE_SOURCES = ("google_flights_alert", "booking", "web", "user", "travelpayouts")
PriceSource: TypeAlias = Literal["google_flights_alert", "booking", "web", "user", "travelpayouts"]

TRIP_STATUS_FILTERS = ("current", "upcoming", "ongoing", "past", "all")
TripStatusFilter: TypeAlias = Literal["current", "upcoming", "ongoing", "past", "all"]


def in_clause(column: str, values: tuple[str, ...]) -> str:
    """SQL text for a CHECK constraint restricting `column` to `values`."""
    return "{} IN ({})".format(column, ", ".join(f"'{v}'" for v in values))
