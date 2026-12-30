from unittest.mock import AsyncMock

import pytest

from app.features.finance.settings.service import CYCLE_START_DAY_KEY, FinanceSettingsService
from app.features.finance.settings.schemas import FinanceSettingsRead, FinanceSettingsUpdate


@pytest.fixture
def service():
    svc = FinanceSettingsService.__new__(FinanceSettingsService)
    svc._settings = AsyncMock()
    return svc


class TestGet:
    async def test_defaults_to_one_when_unset(self, service):
        service._settings.list_values.return_value = {}

        result = await service.get()

        assert result == FinanceSettingsRead(cycle_start_day=1)
        # The import matching constants the import used before they became settings.
        assert (result.import_knn_limit, result.import_knn_threshold, result.import_knn_min_vote) == (7, 0.72, 0.7)
        assert result.import_near_duplicate_days == 7

    async def test_planning_settings(self, service):
        stored = {
            "finance.planning_net_income": "1800.5", "finance.emergency_fund_months": "4",
            "finance.emergency_fund_account_ids": "3,5", "finance.planning_excluded_account_ids": "9",
        }
        service._settings.list_values.return_value = stored

        result = await service.get()

        assert result.planning_net_income == 1800.5
        assert result.emergency_fund_months == 4
        assert result.emergency_fund_target is None
        assert (result.emergency_fund_account_ids, result.planning_excluded_account_ids) == ("3,5", "9")

    async def test_planning_defaults(self, service):
        service._settings.list_values.return_value = {}

        result = await service.get()

        assert result.planning_net_income is None
        assert result.emergency_fund_months == 6
        assert (result.emergency_fund_account_ids, result.planning_excluded_account_ids) == ("", "")

    async def test_returns_stored_value(self, service):
        service._settings.list_values.return_value = {CYCLE_START_DAY_KEY: "25"}

        result = await service.get()

        assert result == FinanceSettingsRead(cycle_start_day=25)


    async def test_blank_row_falls_back_to_default(self, service):
        service._settings.list_values.return_value = {key: "" for key in (CYCLE_START_DAY_KEY, "finance.planning_net_income")}

        result = await service.get()

        assert result == FinanceSettingsRead(cycle_start_day=1)


    async def test_reads_every_setting_in_one_query(self, service):
        service._settings.list_values.return_value = {}

        await service.get()

        service._settings.list_values.assert_awaited_once_with("finance.")
        service._settings.get_value.assert_not_called()


class TestGetCycleStartDay:
    async def test_returns_int(self, service):
        service._settings.list_values.return_value = {CYCLE_START_DAY_KEY: "25"}

        value = await service.get_cycle_start_day()

        assert value == 25


class TestUpdate:
    async def test_stores_as_string_and_returns_read_model(self, service):
        service._settings.list_values.return_value = {CYCLE_START_DAY_KEY: "25"}
        result = await service.update(FinanceSettingsUpdate(cycle_start_day=25))

        service._settings.set_value.assert_called_once_with(CYCLE_START_DAY_KEY, "25")
        assert result == FinanceSettingsRead(cycle_start_day=25)

    async def test_import_threshold_keeps_its_decimals(self, service):
        service._settings.list_values.return_value = {"finance.import_knn_threshold": "0.8"}
        assert (await service.get()).import_knn_threshold == 0.8
