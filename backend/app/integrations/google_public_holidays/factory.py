from app.config import get_settings
from app.integrations.google_public_holidays.client import GooglePublicHolidayClient
from app.integrations.google_public_holidays.provider import GooglePublicHolidayProvider
from app.integrations.null.holiday_provider import NullHolidayProvider
from app.shared.protocols.holiday import HolidayProvider


def get_holiday_client() -> GooglePublicHolidayClient | None:
    s = get_settings()
    if not s.gcp_api_key:
        return None
    return GooglePublicHolidayClient(api_key=s.gcp_api_key)


def get_planning_holiday_provider() -> HolidayProvider | None:
    """Only the first HOLIDAY_CALENDARS entry: the country whose holidays close the user's shops and plans."""
    if get_settings().disable_integrations:
        return NullHolidayProvider()
    client = get_holiday_client()
    if client is None:
        return None
    code, calendar_id = next(iter(get_settings().holiday_calendar_map.items()))
    return GooglePublicHolidayProvider(client, {code: calendar_id})
