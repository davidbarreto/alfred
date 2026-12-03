from datetime import date, timedelta

from unittest.mock import patch

import httpx


def _txn(id=1, merchant="Continente", amount="30.00", type="expense", category_id=None, account_id=1, currency="EUR"):
    return {
        "id": id, "account_id": account_id, "date": "2026-07-14T22:35:14",
        "amount": amount, "currency": currency, "type": type,
        "category_id": category_id, "description": None, "merchant": merchant,
        "source": None, "created_at": "2026-07-14T22:35:14",
    }


def _category(id=1, name="Groceries"):
    return {"id": id, "name": name}


def _account(id=1, name="Checking"):
    return {"id": id, "name": name}


class TestTransactionsPage:
    def test_list_rows_show_the_transaction_tags(self, client, mock_api):
        mock_api["get"].side_effect = [
            [{**_txn(id=1, merchant="Continente"), "tags": ["Travel", "Work"]}],
            None,
            [_category()],
            [],
            [_account()],
            [],
            [],
        ]

        resp = client.get("/finance/transactions")

        assert ">Travel</span>" in resp.text and ">Work</span>" in resp.text

    def test_detail_modal_lists_the_id_and_import_date(self, client, mock_api):
        mock_api["get"].side_effect = [[_txn(id=1)], None, [_category()], [], [_account()], [], []]

        resp = client.get("/finance/transactions")

        assert '["Id", c.id ? `#${c.id}` : null]' in resp.text
        assert '[c.import_batch_id ? "Imported" : "Added", _txnAddedText(c)]' in resp.text

    def test_open_param_opens_that_transaction_in_the_edit_modal(self, client, mock_api):
        mock_api["get"].side_effect = [
            [_txn(id=1, merchant="Continente")],
            None,
            [_category()],
            [],
            [_account()],
            [],
            [],
            _txn(id=42, merchant="Some Airline"),
        ]

        resp = client.get("/finance/transactions?open=42")

        assert "openEditTransaction({" in resp.text and "Some Airline" in resp.text

    def test_bulk_add_tags_param_opens_bulk_edit_with_those_tags(self, client, mock_api):
        mock_api["get"].side_effect = [[_txn(id=1)], None, [_category()], [], [_account()], [], []]

        resp = client.get("/finance/transactions?search=UBER&bulk_add_tags=travel,work")

        assert 'url.searchParams.delete("bulk_add_tags")' in resp.text
        assert '[name="add_tags"]\').value = "travel, work";' in resp.text

    def test_no_bulk_add_tags_param_leaves_bulk_edit_closed(self, client, mock_api):
        mock_api["get"].side_effect = [[_txn(id=1)], None, [_category()], [], [_account()], [], []]

        resp = client.get("/finance/transactions")

        assert 'url.searchParams.delete("bulk_add_tags")' not in resp.text

    def test_list_rows_cap_tags_and_count_the_rest(self, client, mock_api):
        mock_api["get"].side_effect = [
            [{**_txn(id=1, merchant="Continente"), "tags": ["A1", "B2", "C3", "D4", "E5"]}],
            None,
            [_category()],
            [],
            [_account()],
            [],
            [],
        ]

        resp = client.get("/finance/transactions")

        assert ">C3</span>" in resp.text
        assert ">D4</span>" not in resp.text
        assert "+2 tags" in resp.text and 'title="D4, E5"' in resp.text

    def test_filters_in_the_query_string_are_restored_and_kept_in_the_url(self, client, mock_api):
        mock_api["get"].side_effect = [
            [], None, [_category()], [{"id": 5, "name": "Travel"}], [_account()], [], [],
        ]

        resp = client.get(
            "/finance/transactions?tags=Travel&tags_mode=any&sort=amount_desc&merchant=Cafe&from_date=2026-07-01"
        )

        assert 'value="Cafe"' in resp.text and 'value="2026-07-01"' in resp.text
        assert 'value="amount_desc" selected' in resp.text
        assert "checked" in resp.text[resp.text.index('value="Travel"'):][:120]
        assert "history.replaceState" in resp.text

    def test_tags_mode_none_is_passed_restored_and_summarised(self, client, mock_api):
        mock_api["get"].side_effect = [
            [], None, [_category()], [{"id": 5, "name": "Travel"}], [_account()], [], [],
        ]

        resp = client.get("/finance/transactions?tags=Travel&tags_mode=none")

        params = mock_api["get"].call_args_list[0].kwargs.get("params", {})
        assert params.get("tags_mode") == "none"
        assert 'value="none"\n                checked' in resp.text
        summary = resp.text[resp.text.index('id="txn-filter-tags-summary"'):][:120]
        assert "Not 1 tag" in summary

    def test_amount_range_filter_is_restored_and_shows_the_clear_button(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [_category()], [{"id": 5, "name": "Travel"}], [_account()], [], []]

        resp = client.get("/finance/transactions?min_amount=10&max_amount=50.5")

        assert 'id="txn-filter-min-amount"' in resp.text and 'value="10"' in resp.text
        assert 'value="50.5"' in resp.text
        assert "hidden" not in resp.text[resp.text.index('id="txn-clear-filters"'):][:250]
        params = mock_api["get"].call_args_list[0].kwargs.get("params", {})
        assert params.get("min_amount") == "10" and params.get("max_amount") == "50.5"

    def test_clear_buttons_exist_and_start_hidden_without_filters(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [_category()], [{"id": 5, "name": "Travel"}], [_account()], [], []]

        resp = client.get("/finance/transactions")

        clear_all = resp.text[resp.text.index('id="txn-clear-filters"'):][:250]
        clear_tags = resp.text[resp.text.index('id="txn-filter-tags-clear"'):][:250]
        assert "hidden" in clear_all and "clearTxnFilters()" in resp.text
        assert "hidden" in clear_tags and "clearTxnTagFilters()" in resp.text

    def test_clear_buttons_visible_when_tags_are_filtered(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [_category()], [{"id": 5, "name": "Travel"}], [_account()], [], []]

        resp = client.get("/finance/transactions?tags=Travel")

        clear_all = resp.text[resp.text.index('id="txn-clear-filters"'):][:250]
        clear_tags = resp.text[resp.text.index('id="txn-filter-tags-clear"'):][:250]
        assert "hidden" not in clear_all.split(">")[0]
        assert "hidden" not in clear_tags.split(">")[0]

    def test_renders_transactions(self, client, mock_api):
        mock_api["get"].side_effect = [
            [_txn(id=1, merchant="Continente")],
            None,
            [_category()],
            [],
            [_account()],
            [],
            [],
        ]

        resp = client.get("/finance/transactions")

        assert resp.status_code == 200
        assert "Continente" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/transactions", follow_redirects=False)

        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")

    def test_type_filter_passed_to_api(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        client.get("/finance/transactions?type=income")

        calls = mock_api["get"].call_args_list
        txn_call = next(c for c in calls if c.args[0] == "/finance/transactions")
        assert txn_call.kwargs["params"]["type"] == "income"

    def test_tags_and_tags_mode_passed_to_api(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        client.get("/finance/transactions?tags=Travel&tags=Barcelona&tags_mode=any")

        calls = mock_api["get"].call_args_list
        txn_call = next(c for c in calls if c.args[0] == "/finance/transactions")
        assert txn_call.kwargs["params"]["tags"] == ["Travel", "Barcelona"]
        assert txn_call.kwargs["params"]["tags_mode"] == "any"

    def test_tags_mode_defaults_to_unset_when_not_passed(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        client.get("/finance/transactions?tags=Travel")

        calls = mock_api["get"].call_args_list
        txn_call = next(c for c in calls if c.args[0] == "/finance/transactions")
        assert "tags_mode" not in txn_call.kwargs["params"]

    def test_merchant_filter_passed_to_api(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        client.get("/finance/transactions?merchant=Continente")

        calls = mock_api["get"].call_args_list
        txn_call = next(c for c in calls if c.args[0] == "/finance/transactions")
        assert txn_call.kwargs["params"]["merchant"] == "Continente"

    def test_search_filter_passed_to_api_and_restored_in_the_input(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        resp = client.get("/finance/transactions?search=PAGAMENTO")

        calls = mock_api["get"].call_args_list
        txn_call = next(c for c in calls if c.args[0] == "/finance/transactions")
        assert txn_call.kwargs["params"]["search"] == "PAGAMENTO"
        assert 'id="txn-filter-search"' in resp.text and 'value="PAGAMENTO"' in resp.text

    def test_uncategorized_filter_passed_to_api(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        client.get("/finance/transactions?uncategorized=true")

        calls = mock_api["get"].call_args_list
        txn_call = next(c for c in calls if c.args[0] == "/finance/transactions")
        assert txn_call.kwargs["params"]["uncategorized"] == "true"
        assert "category_id" not in txn_call.kwargs["params"]

    def test_offset_passed_to_api(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        client.get("/finance/transactions?offset=20")

        calls = mock_api["get"].call_args_list
        txn_call = next(c for c in calls if c.args[0] == "/finance/transactions")
        assert txn_call.kwargs["params"]["offset"] == 20

    def test_sort_filter_passed_to_api(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        client.get("/finance/transactions?sort=amount_asc")

        calls = mock_api["get"].call_args_list
        txn_call = next(c for c in calls if c.args[0] == "/finance/transactions")
        assert txn_call.kwargs["params"]["sort"] == "amount_asc"

    def test_sum_endpoint_called_with_same_filters(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        client.get("/finance/transactions?type=expense")

        calls = mock_api["get"].call_args_list
        sum_call = next(c for c in calls if c.args[0] == "/finance/transactions/sum")
        assert sum_call.kwargs["params"]["type"] == "expense"

    def test_renders_net_sum_widget(self, client, mock_api):
        mock_api["get"].side_effect = [
            [_txn(id=1)],
            {"total": "-45.00", "transaction_count": 3, "currency": "EUR"},
            [],
            [],
            [],
            [],
            [],
        ]

        resp = client.get("/finance/transactions")

        assert "3 transactions matching filters" in resp.text


class TestInstallmentPlanDetailTags:
    def _get(self, client, mock_api, txn):
        plan = {
            "id": 5, "description": "Laptop", "total_installments": 3, "captured_installments": 1,
            "account_id": 1, "opened_date": "2026-07-01", "original_amount": "300.00",
            "plan_ref": "REF1", "status": "active", "total_duty_paid": "0.00", "total_interest_paid": "0.00",
        }
        data = {
            "/finance/installment-plans/5": plan,
            "/finance/transactions": [txn],
            "/finance/installment-plans/5/slots": [],
            "/finance/categories": [_category()],
            "/finance/accounts": [_account()],
            "/finance/tags": [{"id": 1, "name": "Travel"}],
        }

        async def fake_get(path, *args, **kwargs):
            return data.get(path, [])

        mock_api["get"].side_effect = fake_get
        return client.get("/finance/installments/5")

    def test_rows_show_tags_and_edit_modal_has_a_tags_input(self, client, mock_api):
        resp = self._get(client, mock_api, {**_txn(id=1), "tags": ["Travel", "Work"]})

        assert ">Travel</span>" in resp.text and ">Work</span>" in resp.text
        assert 'name="tags"' in resp.text and "data-tag-input" in resp.text
        assert "&#34;Travel&#34;" in resp.text or '["Travel"]' in resp.text

    def test_rows_cap_tags_and_count_the_rest(self, client, mock_api):
        resp = self._get(client, mock_api, {**_txn(id=1), "tags": ["A1", "B2", "C3", "D4", "E5"]})

        assert ">C3</span>" in resp.text and ">D4</span>" not in resp.text
        assert "+2" in resp.text


class TestTransactionsListFragment:
    def test_shows_next_when_more_than_page_size(self, client, mock_api):
        mock_api["get"].side_effect = [
            [_txn(id=i) for i in range(21)],
            None,
            [],
            [],
            [],
            [],
            [],
        ]

        resp = client.get("/finance/transactions/list")

        assert resp.status_code == 200
        assert "changeTxnPage(1)" in resp.text

    def test_no_pagination_footer_for_short_list(self, client, mock_api):
        mock_api["get"].side_effect = [[_txn(id=1)], None, [], [], [], [], []]

        resp = client.get("/finance/transactions/list")

        assert resp.status_code == 200
        assert "changeTxnPage(1)" not in resp.text

    def test_empty_state_message(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        resp = client.get("/finance/transactions/list")

        assert "No transactions match these filters" in resp.text

    def test_uses_symbol_for_non_major_currency(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/finance/transactions":
                return [_txn(id=1, currency="PLN")]
            if path == "/finance/currencies":
                return [{"code": "PLN", "symbol": "zł", "name": "Polish Zloty"}]
            return []
        mock_api["get"].side_effect = fake_get

        resp = client.get("/finance/transactions/list")

        assert "zł" in resp.text


class TestDeleteTransaction:
    def test_delete_with_offset_renders_list_partial(self, client, mock_api):
        mock_api["get"].side_effect = [[_txn(id=2)], None, [], [], [], [], []]

        resp = client.delete("/finance/transactions/1?offset=0")

        assert resp.status_code == 200
        mock_api["delete"].assert_any_await("/finance/transactions/1")
        # the paginated list partial targets #txn-list-full; the dashboard one targets #transaction-list
        assert 'hx-target="#txn-list-full"' in resp.text

    def test_delete_without_offset_renders_dashboard_partial(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/finance/transactions":
                return [_txn(id=2)]
            return []
        mock_api["get"].side_effect = fake_get

        resp = client.delete("/finance/transactions/1")

        assert resp.status_code == 200
        mock_api["delete"].assert_any_await("/finance/transactions/1")

    def test_requires_authentication(self, anon_client):
        resp = anon_client.delete("/finance/transactions/1", follow_redirects=False)

        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestFinanceDashboardCurrency:
    def _fake_get(self, calls, accounts):
        async def fake(path, params=None):
            calls.append((path, params or {}))
            if path == "/finance/accounts":
                return accounts
            if path == "/finance/currencies":
                return [
                    {"code": "EUR", "symbol": "€", "name": "Euro"},
                    {"code": "BRL", "symbol": "R$", "name": "Brazilian Real"},
                    {"code": "USD", "symbol": "$", "name": "US Dollar"},
                    {"code": "GBP", "symbol": "£", "name": "British Pound"},
                ]
            return []
        return fake

    def test_defaults_to_eur_and_fetches_budgets(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls, [{"id": 1, "name": "Checking", "currency": "EUR"}]
        )

        resp = client.get("/finance/")

        assert resp.status_code == 200
        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call["currency"] == "EUR"
        assert any(path == "/finance/budgets/status" for path, _ in calls)

    def test_header_links_to_budgets_page(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([], [{"id": 1, "name": "Checking", "currency": "EUR"}])

        resp = client.get("/finance/")

        assert 'href="/finance/budgets"' in resp.text
        assert "ti-target" in resp.text
        assert 'href="/finance/budgets/overview"' in resp.text

    def test_brl_view_filters_and_skips_budgets(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls,
            [
                {"id": 1, "name": "Checking", "currency": "EUR"},
                {"id": 2, "name": "Conta BR", "currency": "BRL"},
            ],
        )

        resp = client.get("/finance/?currency=BRL")

        assert resp.status_code == 200
        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call["currency"] == "BRL"
        txn_call = next(p for path, p in calls if path == "/finance/transactions")
        assert txn_call["currency"] == "BRL"
        assert not any(path == "/finance/budgets/status" for path, _ in calls)
        assert 'R$' in resp.text or "R$" in resp.text

    def test_currency_toggle_shown_only_with_multiple_currencies(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls,
            [
                {"id": 1, "name": "Checking", "currency": "EUR"},
                {"id": 2, "name": "Conta BR", "currency": "BRL"},
            ],
        )

        resp = client.get("/finance/")

        assert "?period=this+month&currency=BRL" in resp.text.replace("&amp;", "&")

    def test_no_toggle_for_single_currency(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls, [{"id": 1, "name": "Checking", "currency": "EUR"}]
        )

        resp = client.get("/finance/")

        assert "currency=BRL" not in resp.text

    def test_global_pill_shown_alongside_multiple_currencies(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls,
            [
                {"id": 1, "name": "Checking", "currency": "EUR"},
                {"id": 2, "name": "Conta BR", "currency": "BRL"},
            ],
        )

        resp = client.get("/finance/")

        assert "currency=GLOBAL" in resp.text
        assert ">Global<" in resp.text

    def test_no_global_pill_for_single_currency(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [], [{"id": 1, "name": "Checking", "currency": "EUR"}]
        )

        resp = client.get("/finance/")

        assert "currency=GLOBAL" not in resp.text

    def test_global_view_sums_across_currencies_and_skips_budgets(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls,
            [
                {"id": 1, "name": "Checking", "currency": "EUR"},
                {"id": 2, "name": "Conta BR", "currency": "BRL"},
            ],
        )

        resp = client.get("/finance/?currency=GLOBAL")

        assert resp.status_code == 200
        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call["currency"] == "GLOBAL"
        assert not any(path == "/finance/budgets/status" for path, _ in calls)

    def test_global_view_explains_budgets_are_eur_only(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls,
            [
                {"id": 1, "name": "Checking", "currency": "EUR"},
                {"id": 2, "name": "Conta BR", "currency": "BRL"},
            ],
        )

        resp = client.get("/finance/?currency=GLOBAL")

        assert "no budgets configured" not in resp.text
        assert "budgets are EUR only" in resp.text

    def test_renders_transaction_list_with_account_and_category_names(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/accounts":
                return [{"id": 1, "name": "Checking", "currency": "EUR"}]
            if path == "/finance/categories":
                return [_category(id=1, name="Groceries")]
            if path == "/finance/transactions":
                return [_txn(id=1, account_id=1, category_id=1)]
            return []

        mock_api["get"].side_effect = fake

        resp = client.get("/finance/")

        assert resp.status_code == 200
        assert "Checking" in resp.text
        assert "Groceries" in resp.text


class TestFinanceDashboardCategoryLinks:
    def test_breakdown_rows_link_to_filtered_transactions(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/accounts":
                return [{"id": 1, "name": "Checking", "currency": "EUR"}]
            if path == "/finance/transactions/by-category":
                return {"items": [
                    {"category_id": 7, "category_name": "Groceries", "total": "50.00", "transaction_count": 3},
                    {"category_id": None, "category_name": None, "total": "20.00", "transaction_count": 2},
                ]}
            return []

        mock_api["get"].side_effect = fake

        resp = client.get("/finance/")

        assert resp.status_code == 200
        assert 'href="/finance/transactions?type=expense&category_id=7&currency=EUR' in resp.text
        assert 'href="/finance/transactions?type=expense&uncategorized=true&currency=EUR' in resp.text


class TestFinanceDashboardIsLight:
    """The dashboard keeps totals and lists; chart aggregates live on /finance/insights."""

    _CHART_PATHS = (
        "/finance/transactions/over-time",
        "/finance/transactions/by-account",
        "/finance/transactions/income-vs-expense-over-time",
        "/finance/transactions/net-worth",
    )

    def test_does_not_fetch_chart_aggregates_or_load_chartjs(self, client, mock_api):
        calls = []

        async def fake(path, params=None):
            calls.append(path)
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/")

        assert resp.status_code == 200
        assert not any(path in self._CHART_PATHS for path in calls)
        assert "chart.umd" not in resp.text
        assert 'href="/finance/insights"' in resp.text

    def test_fetches_run_concurrently(self, client, mock_api):
        import asyncio

        in_flight = 0
        peak = 0

        async def fake(path, params=None):
            nonlocal in_flight, peak
            in_flight += 1
            peak = max(peak, in_flight)
            await asyncio.sleep(0.01)
            in_flight -= 1
            return []
        mock_api["get"].side_effect = fake

        client.get("/finance/")

        assert peak > 1

    def test_one_failing_call_does_not_blank_the_page(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/transactions/report":
                raise httpx.ConnectError("boom")
            if path == "/finance/accounts":
                return [{"id": 1, "name": "Checking", "currency": "EUR"}]
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/")

        assert resp.status_code == 200
        assert "Checking" in resp.text


class TestFinanceInsightsPage:
    def _fake_get(self, calls, **responses):
        async def fake(path, params=None):
            calls.append((path, params or {}))
            if path == "/finance/accounts":
                return [{"id": 1, "name": "Checking", "currency": "EUR"}]
            return responses.get(path, [])
        return fake

    def test_renders_all_chart_canvases(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [],
            **{
                "/finance/transactions/report": {
                    "total": "10.00", "currency": "EUR", "from_date": "2026-06-01", "to_date": "2026-06-30",
                    "transaction_count": 1,
                },
                "/finance/transactions/by-category": {"items": [
                    {"category_id": 1, "category_name": "Groceries", "total": "10.00", "transaction_count": 1},
                ]},
                "/finance/transactions/over-time": {"items": [{"period": "2026-06-01", "total": "10.00"}]},
                "/finance/transactions/by-account": {"items": [{"account_name": "Checking", "total": "10.00"}]},
                "/finance/transactions/income-vs-expense-over-time": {"items": [
                    {"period": "2026-06-01", "income": "5.00", "expense": "10.00"},
                ]},
                "/finance/transactions/net-worth": {"items": [{"period": "2026-06", "total": "100.00"}]},
                "/finance/budgets/status": [
                    {"category_name": "Groceries", "limit_amount": "50.00", "spent": "10.00"},
                ],
            },
        )

        resp = client.get("/finance/insights")

        assert resp.status_code == 200
        for canvas in ("category", "time", "account", "income-expense", "net-worth", "budget"):
            assert f'id="chart-{canvas}"' in resp.text

    def test_net_worth_is_always_the_trailing_year_in_months(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls)

        with patch("app.routes.finance.local_today", return_value=date(2026, 7, 15)):
            client.get("/finance/insights?period=this month")

        net_worth_call = next(p for path, p in calls if path == "/finance/transactions/net-worth")
        assert net_worth_call == {"currency": "EUR", "group_by": "month", "from_date": "2025-07-15"}

    def test_chart_calls_honour_range_and_currency(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls)

        client.get("/finance/insights?from_date=2026-01-01&to_date=2026-03-15&currency=BRL")

        by_account = next(p for path, p in calls if path == "/finance/transactions/by-account")
        assert by_account == {"from_date": "2026-01-01", "to_date": "2026-03-15", "currency": "BRL"}
        assert not any(path == "/finance/budgets/status" for path, _ in calls)

    def test_period_chips_link_back_to_insights(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])

        resp = client.get("/finance/insights")

        assert 'href="/finance/insights?period=this quarter' in resp.text

    def test_failing_aggregate_shows_empty_state_not_500(self, client, mock_api):
        async def fake(path, params=None):
            raise httpx.ConnectError("boom")
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/insights")

        assert resp.status_code == 200
        assert "No data to chart" in resp.text

    def _tagged_responses(self):
        return {
            "/finance/tags": [{"id": 1, "name": "Travel"}, {"id": 2, "name": "Rome"}],
            "/finance/transactions/report": {
                "total": "120.00", "currency": "EUR", "from_date": "2026-06-01", "to_date": "2026-06-30",
                "transaction_count": 3,
            },
            "/finance/transactions/by-category": {"items": [
                {"category_id": 1, "category_name": "Restaurant", "total": "80.00", "transaction_count": 2},
            ]},
            "/finance/transactions/over-time": {"items": [{"period": "2026-06-02", "total": "120.00"}]},
            "/finance/transactions/top": {"transactions": [
                {"date": "2026-06-02T00:00:00", "description": "Trattoria", "amount": "-60.00"},
            ]},
        }

    def test_by_tag_section_scopes_calls_to_selected_tags(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls, **self._tagged_responses())

        resp = client.get("/finance/insights?tags=Travel,Rome&tags_mode=any")

        assert resp.status_code == 200
        scoped = [p for path, p in calls if path == "/finance/transactions/by-category" and p.get("tags")]
        assert scoped and scoped[0]["tags"] == ["Travel", "Rome"]
        assert scoped[0]["tags_mode"] == "any"
        assert 'id="chart-tag-category"' in resp.text
        assert 'id="chart-tag-time"' in resp.text
        assert "Trattoria" in resp.text

    def test_category_charts_stay_unscoped_when_tags_selected(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls, **self._tagged_responses())

        client.get("/finance/insights?tags=Travel")

        unscoped = [p for path, p in calls if path == "/finance/transactions/by-category" and "tags" not in p]
        assert len(unscoped) == 1

    def test_by_tag_section_prompts_when_no_tag_selected(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls, **self._tagged_responses())

        resp = client.get("/finance/insights")

        assert "Pick one or more tags" in resp.text
        assert not any(p.get("tags") for _, p in calls)

    def test_by_tag_section_explains_when_no_tags_exist(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])

        resp = client.get("/finance/insights")

        assert "No tags yet" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/insights", follow_redirects=False)

        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestFinanceInsightsGrouping:
    def _fake_get(self, calls, accounts, spending=None, over_time=None):
        async def fake(path, params=None):
            params = params or {}
            calls.append((path, params))
            if path == "/finance/accounts":
                return accounts
            if path == "/finance/transactions/report" and spending is not None:
                return spending
            if path == "/finance/transactions/over-time" and over_time is not None:
                return over_time
            return []
        return fake

    def test_long_range_groups_spending_by_month(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls,
            [{"id": 1, "name": "Checking", "currency": "EUR"}],
            spending={"total": "10.00", "currency": "EUR", "from_date": "2026-01-01", "to_date": "2026-06-30", "transaction_count": 1},
            over_time={"items": [{"period": "2026-01", "total": "10.00"}]},
        )

        resp = client.get("/finance/insights?period=this semester")

        assert "(month)" in resp.text.lower()
        over_time_call = next(p for path, p in calls if path == "/finance/transactions/over-time")
        assert over_time_call["group_by"] == "month"

    def test_short_range_groups_spending_by_day(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls,
            [{"id": 1, "name": "Checking", "currency": "EUR"}],
            spending={"total": "10.00", "currency": "EUR", "from_date": "2026-06-01", "to_date": "2026-06-30", "transaction_count": 1},
            over_time={"items": [{"period": "2026-06-01", "total": "10.00"}]},
        )

        resp = client.get("/finance/insights?period=this month")

        assert "(day)" in resp.text.lower()
        over_time_call = next(p for path, p in calls if path == "/finance/transactions/over-time")
        assert over_time_call["group_by"] == "day"

    def test_over_time_endpoint_used_instead_of_capped_raw_fetch(self, client, mock_api):
        """Regression test: the dashboard chart must be powered by the unbounded
        SQL aggregate endpoint, not a raw transaction fetch capped at a row limit
        that would silently drop older months for busy date ranges."""
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls,
            [{"id": 1, "name": "Checking", "currency": "EUR"}],
            spending={"total": "10.00", "currency": "EUR", "from_date": "2026-01-01", "to_date": "2026-12-31", "transaction_count": 1},
            over_time={"items": [
                {"period": "2026-01", "total": "10.00"},
                {"period": "2026-06", "total": "20.00"},
            ]},
        )

        client.get("/finance/insights?period=this year")

        assert not any("limit" in p and p.get("limit") == 500 for path, p in calls if path == "/finance/transactions")
        over_time_call = next(p for path, p in calls if path == "/finance/transactions/over-time")
        assert "limit" not in over_time_call


class TestFinanceDashboardPeriods:
    def _fake_get(self, calls, accounts, spending=None, by_category=None, over_time=None):
        async def fake(path, params=None):
            params = params or {}
            calls.append((path, params))
            if path == "/finance/accounts":
                return accounts
            if path == "/finance/transactions/report" and spending is not None:
                return spending
            if path == "/finance/transactions/by-category" and by_category is not None:
                return by_category
            if path == "/finance/transactions/over-time" and over_time is not None:
                return over_time
            return []
        return fake

    def test_quarter_and_semester_chips_present(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [], [{"id": 1, "name": "Checking", "currency": "EUR"}]
        )

        resp = client.get("/finance/")

        assert "This quarter" in resp.text
        assert "This semester" in resp.text
        assert "period=this quarter" in resp.text
        assert "period=this semester" in resp.text

    def test_all_time_chip_present(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [], [{"id": 1, "name": "Checking", "currency": "EUR"}]
        )

        resp = client.get("/finance/insights?period=all time")

        assert "All time" in resp.text and "period=all time" in resp.text

    def test_quarter_period_passed_to_api(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls, [{"id": 1, "name": "Checking", "currency": "EUR"}]
        )

        resp = client.get("/finance/?period=this quarter")

        assert resp.status_code == 200
        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call["period"] == "this quarter"
        assert "from_date" not in report_call

    def test_custom_range_uses_from_and_to_instead_of_period(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(
            calls, [{"id": 1, "name": "Checking", "currency": "EUR"}]
        )

        resp = client.get("/finance/?from_date=2026-01-01&to_date=2026-03-15")

        assert resp.status_code == 200
        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call == {"from_date": "2026-01-01", "to_date": "2026-03-15", "currency": "EUR"}
        assert "period" not in report_call
        txn_call = next(p for path, p in calls if path == "/finance/transactions" and p.get("limit") == 15)
        assert txn_call["from_date"] == "2026-01-01"
        assert txn_call["to_date"] == "2026-03-15"

    def test_custom_range_button_shows_selected_dates(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [], [{"id": 1, "name": "Checking", "currency": "EUR"}]
        )

        resp = client.get("/finance/?from_date=2026-01-01&to_date=2026-03-15")

        assert "2026-01-01 → 2026-03-15" in resp.text
        assert 'value="2026-01-01"' in resp.text
        assert 'value="2026-03-15"' in resp.text

    def test_no_quick_period_highlighted_when_custom_active(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [], [{"id": 1, "name": "Checking", "currency": "EUR"}]
        )

        resp = client.get("/finance/?from_date=2026-01-01&to_date=2026-03-15")

        assert resp.status_code == 200
        # the this-month chip must not carry the active/highlighted classes
        assert 'bg-[#E6F1FB] text-[#0C447C]">This month</a>' not in resp.text

    def test_currency_toggle_preserves_custom_range(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [],
            [
                {"id": 1, "name": "Checking", "currency": "EUR"},
                {"id": 2, "name": "Conta BR", "currency": "BRL"},
            ],
        )

        resp = client.get("/finance/?from_date=2026-01-01&to_date=2026-03-15")

        text = resp.text.replace("&amp;", "&")
        assert "from_date=2026-01-01&to_date=2026-03-15&currency=BRL" in text

    def test_top_category_card_links_to_uncategorized_filter_when_top_is_uncategorized(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [],
            [{"id": 1, "name": "Checking", "currency": "EUR"}],
            by_category={
                "items": [
                    {"category_id": None, "category_name": None, "total": "42.00", "transaction_count": 3},
                ],
                "from_date": "2026-06-01", "to_date": "2026-06-30",
            },
        )

        resp = client.get("/finance/")

        text = resp.text.replace("&amp;", "&")
        assert 'href="/finance/transactions?type=expense&uncategorized=true' in text

    def test_top_category_card_links_to_category_id_filter_when_top_is_categorized(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [],
            [{"id": 1, "name": "Checking", "currency": "EUR"}],
            by_category={
                "items": [
                    {"category_id": 7, "category_name": "Groceries", "total": "42.00", "transaction_count": 3},
                ],
                "from_date": "2026-06-01", "to_date": "2026-06-30",
            },
        )

        resp = client.get("/finance/")

        text = resp.text.replace("&amp;", "&")
        assert 'href="/finance/transactions?type=expense&category_id=7' in text

    def test_new_transaction_refresh_uses_custom_range(self, client, mock_api):
        calls = []

        async def fake_get(path, params=None):
            calls.append((path, params or {}))
            return []
        mock_api["get"].side_effect = fake_get
        mock_api["post"].return_value = {"id": 99}

        resp = client.post(
            "/finance/transactions?from_date=2026-01-01&to_date=2026-03-15",
            data={"amount": "10.00", "date": "2026-02-01", "type": "expense", "account_id": "1"},
        )

        assert resp.status_code == 200
        txn_call = next(p for path, p in calls if path == "/finance/transactions")
        assert txn_call["from_date"] == "2026-01-01"
        assert txn_call["to_date"] == "2026-03-15"


class TestNewTransactionTripTags:
    async def _get(self, path, params=None):
        return []

    def _post(self, client, mock_api, **extra):
        mock_api["get"].side_effect = self._get
        mock_api["post"].return_value = {"id": 99}
        client.post("/finance/transactions", data={
            "amount": "10.00", "date": "2026-08-24", "type": "expense", "account_id": "1", **extra,
        })
        return mock_api["post"].await_args.kwargs["json"]

    def test_trip_tags_are_kept_unless_unticked(self, client, mock_api):
        assert self._post(client, mock_api)["trip_tags"] is True
        mock_api["post"].reset_mock()
        assert self._post(client, mock_api, trip_tags="1")["trip_tags"] is True
        mock_api["post"].reset_mock()
        assert self._post(client, mock_api, trip_tags="0")["trip_tags"] is False

    def test_the_form_asks_for_the_day_trip_tags(self, client, mock_api):
        mock_api["get"].return_value = {"names": ["2026", "travel"]}
        assert client.get("/finance/trip-tags?date=2026-08-24").json() == {"names": ["2026", "travel"]}
        mock_api["get"].assert_awaited_once_with("/travel/trip-tags", params={"day": "2026-08-24"})

    def test_no_suggestion_when_the_backend_fails(self, client, mock_api):
        import httpx

        mock_api["get"].side_effect = httpx.ConnectError("down")
        assert client.get("/finance/trip-tags?date=2026-08-24").json() == {"names": []}


class TestUpdateTransaction:
    def _fake_get(self, calls, extra=None):
        extra = extra or {}
        async def fake(path, params=None):
            calls.append((path, params or {}))
            return extra.get(path, [])
        return fake

    def test_offset_present_renders_list_partial(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls)
        mock_api["patch"].return_value = {"id": 1}

        resp = client.patch(
            "/finance/transactions/1?offset=20",
            data={"amount": "10.00", "date": "2026-06-01", "type": "expense", "account_id": "1"},
        )

        assert resp.status_code == 200
        mock_api["patch"].assert_awaited_once()
        assert mock_api["patch"].call_args.args[0] == "/finance/transactions/1"
        # list-page context fetches paginated transactions, not the dashboard's range-scoped ones
        assert any(p.get("offset") == 20 for path, p in calls if path == "/finance/transactions")

    def test_parses_comma_separated_tags(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls)
        mock_api["patch"].return_value = {"id": 1}

        client.patch(
            "/finance/transactions/1?offset=0",
            data={
                "amount": "10.00", "date": "2026-06-01", "type": "expense", "account_id": "1",
                "tags": " Travel ,  Work,,",
            },
        )

        assert mock_api["patch"].call_args.kwargs["json"]["tags"] == ["Travel", "Work"]

    def test_blank_tags_field_sends_empty_list(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls)
        mock_api["patch"].return_value = {"id": 1}

        client.patch(
            "/finance/transactions/1?offset=0",
            data={"amount": "10.00", "date": "2026-06-01", "type": "expense", "account_id": "1"},
        )

        assert mock_api["patch"].call_args.kwargs["json"]["tags"] == []

    def test_no_offset_renders_dashboard_partial(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls)
        mock_api["patch"].return_value = {"id": 1}

        resp = client.patch(
            "/finance/transactions/1?period=this quarter&currency=BRL",
            data={"amount": "10.00", "date": "2026-06-01", "type": "expense", "account_id": "1"},
        )

        assert resp.status_code == 200
        txn_call = next(p for path, p in calls if path == "/finance/transactions")
        assert txn_call["period"] == "this quarter"
        assert txn_call["currency"] == "BRL"

    def test_payload_always_includes_clearable_fields(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])
        mock_api["patch"].return_value = {"id": 1}

        client.patch(
            "/finance/transactions/1?period=this month",
            data={
                "amount": "10.00", "date": "2026-06-01", "type": "expense", "account_id": "1",
                "merchant": "", "description": "", "note": "", "category_id": "",
            },
        )

        payload = mock_api["patch"].call_args.kwargs["json"]
        assert payload["merchant"] is None
        assert payload["description"] is None
        assert payload["note"] is None
        assert payload["category_id"] is None

    def test_category_and_note_forwarded_when_set(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])
        mock_api["patch"].return_value = {"id": 1}

        client.patch(
            "/finance/transactions/1?period=this month",
            data={
                "amount": "10.00", "date": "2026-06-01", "type": "expense", "account_id": "1",
                "category_id": "5", "note": "Kenai's lunch",
            },
        )

        payload = mock_api["patch"].call_args.kwargs["json"]
        assert payload["category_id"] == 5
        assert payload["note"] == "Kenai's lunch"

    def test_backend_failure_returns_error(self, client, mock_api):
        mock_api["patch"].side_effect = httpx.HTTPError("boom")

        resp = client.patch(
            "/finance/transactions/1?period=this month",
            data={"amount": "10.00", "date": "2026-06-01", "type": "expense", "account_id": "1"},
        )

        assert resp.status_code == 422

    def test_requires_authentication(self, anon_client):
        resp = anon_client.patch(
            "/finance/transactions/1",
            data={"amount": "10.00", "date": "2026-06-01", "type": "expense", "account_id": "1"},
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestFinanceSessionPersistence:
    def _fake_get(self):
        async def fake(path, params=None):
            return []
        return fake

    def test_explicit_period_is_remembered_on_next_bare_visit(self, client, mock_api):
        calls = []
        async def fake(path, params=None):
            calls.append((path, params or {}))
            return []
        mock_api["get"].side_effect = fake

        client.get("/finance/?period=this quarter")
        calls.clear()
        client.get("/finance/")

        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call["period"] == "this quarter"

    def test_custom_range_is_remembered_on_next_bare_visit(self, client, mock_api):
        calls = []
        async def fake(path, params=None):
            calls.append((path, params or {}))
            return []
        mock_api["get"].side_effect = fake

        client.get("/finance/?from_date=2026-01-01&to_date=2026-03-15")
        calls.clear()
        client.get("/finance/")

        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call == {"from_date": "2026-01-01", "to_date": "2026-03-15", "currency": "EUR"}

    def test_explicit_query_param_overrides_remembered_range(self, client, mock_api):
        calls = []
        async def fake(path, params=None):
            calls.append((path, params or {}))
            return []
        mock_api["get"].side_effect = fake

        client.get("/finance/?period=this quarter")
        calls.clear()
        client.get("/finance/?period=this year")

        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call["period"] == "this year"

    def test_currency_is_remembered_on_next_bare_visit(self, client, mock_api):
        calls = []
        async def fake(path, params=None):
            calls.append((path, params or {}))
            if path == "/finance/accounts":
                return [{"id": 1, "name": "Conta BR", "currency": "BRL"}]
            return []
        mock_api["get"].side_effect = fake

        client.get("/finance/?currency=BRL")
        calls.clear()
        client.get("/finance/")

        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call["currency"] == "BRL"

    def test_fresh_session_defaults_to_this_month_and_eur(self, client, mock_api):
        calls = []
        async def fake(path, params=None):
            calls.append((path, params or {}))
            return []
        mock_api["get"].side_effect = fake

        client.get("/finance/")

        report_call = next(p for path, p in calls if path == "/finance/transactions/report")
        assert report_call["period"] == "this month"
        assert report_call["currency"] == "EUR"


def _full_account(id=1, name="PoupUP", type="savings", currency="EUR", auto_mirror_transfers=False):
    return {
        "id": id, "name": name, "type": type, "currency": currency, "balance": "500.00",
        "institution": None, "credit_limit": None, "is_active": True,
        "opening_balance": None, "opening_balance_date": None,
        "auto_mirror_transfers": auto_mirror_transfers,
    }


class TestEditAccountPage:
    def test_renders_account_fields(self, client, mock_api):
        mock_api["get"].side_effect = [_full_account(name="PoupUP"), []]

        resp = client.get("/finance/accounts/1/edit")

        assert resp.status_code == 200
        assert "PoupUP" in resp.text

    def test_404_when_account_missing(self, client, mock_api):
        mock_api["get"].side_effect = [None, []]

        resp = client.get("/finance/accounts/999/edit")

        assert resp.status_code == 404

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/accounts/1/edit", follow_redirects=False)

        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestAccountsPage:
    def test_renders_accounts(self, client, mock_api):
        mock_api["get"].side_effect = [[_full_account(name="PoupUP")], []]

        resp = client.get("/finance/accounts")

        assert resp.status_code == 200
        assert "PoupUP" in resp.text

    def test_shows_balance_for_non_credit_accounts(self, client, mock_api):
        mock_api["get"].side_effect = [[_full_account(name="Checking", type="checking")], []]

        resp = client.get("/finance/accounts")

        assert 'id="balance-1"' in resp.text
        assert "500.00" in resp.text

    def test_shows_balance_and_available_for_credit_cards(self, client, mock_api):
        card = _full_account(name="Visa", type="credit_card")
        card.update(balance="-200.00", credit_limit="1000.00")
        mock_api["get"].side_effect = [[card], []]

        resp = client.get("/finance/accounts")

        assert "-200.00" in resp.text
        assert "available 800.00" in " ".join(resp.text.split())

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/accounts", follow_redirects=False)

        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestUpdateAccount:
    def test_submits_expected_payload(self, client, mock_api):
        mock_api["patch"].return_value = _full_account()
        mock_api["get"].side_effect = [[_full_account()], []]

        resp = client.post(
            "/finance/accounts/1/edit",
            data={
                "name": "PoupUP", "type": "savings", "currency": "EUR",
                "institution": "ActivoBank", "credit_limit": "",
                "opening_balance": "1000.00", "opening_balance_date": "2026-08-01",
                "is_active": "on", "auto_mirror_transfers": "on",
            },
        )

        assert resp.status_code == 200
        mock_api["patch"].assert_awaited_once()
        call = mock_api["patch"].await_args
        assert call.args[0] == "/finance/accounts/1"
        payload = call.kwargs["json"]
        assert payload["auto_mirror_transfers"] is True
        assert payload["is_active"] is True
        assert payload["opening_balance"] == "1000.00"

    def test_unchecked_boxes_are_false(self, client, mock_api):
        mock_api["patch"].return_value = _full_account()
        mock_api["get"].side_effect = [[_full_account()], []]

        client.post(
            "/finance/accounts/1/edit",
            data={"name": "PoupUP", "type": "savings", "currency": "EUR"},
        )

        payload = mock_api["patch"].await_args.kwargs["json"]
        assert payload["is_active"] is False
        assert payload["auto_mirror_transfers"] is False

    def test_api_error_shows_message(self, client, mock_api):
        mock_api["patch"].side_effect = httpx.HTTPError("boom")
        mock_api["get"].side_effect = [_full_account(), []]

        resp = client.post(
            "/finance/accounts/1/edit",
            data={"name": "PoupUP", "type": "savings", "currency": "EUR"},
        )

        assert resp.status_code == 200
        assert "Failed to save account" in resp.text


class TestDeleteAccount:
    def _http_status_error(self, detail: str) -> httpx.HTTPStatusError:
        request = httpx.Request("DELETE", "http://backend/finance/accounts/1")
        response = httpx.Response(409, json={"detail": detail}, request=request)
        return httpx.HTTPStatusError("Conflict", request=request, response=response)

    def test_surfaces_transaction_count_from_api(self, client, mock_api):
        mock_api["delete"].side_effect = self._http_status_error(
            "Cannot delete this account: it still has 187 transaction(s). "
            "Deactivate the account instead, or delete its transactions first."
        )
        mock_api["get"].return_value = []

        resp = client.delete("/finance/accounts/1")

        assert resp.status_code == 422
        assert "187 transaction(s)" in resp.text

    def test_generic_error_when_response_not_json(self, client, mock_api):
        request = httpx.Request("DELETE", "http://backend/finance/accounts/1")
        response = httpx.Response(409, content=b"not json", request=request)
        mock_api["delete"].side_effect = httpx.HTTPStatusError(
            "Conflict", request=request, response=response
        )

        resp = client.delete("/finance/accounts/1")

        assert resp.status_code == 422
        assert "Failed to delete account" in resp.text

    def test_successful_delete_refreshes_list(self, client, mock_api):
        mock_api["delete"].return_value = None
        mock_api["get"].return_value = []

        resp = client.delete("/finance/accounts/1")

        assert resp.status_code == 200
        mock_api["delete"].assert_awaited_once_with("/finance/accounts/1")


def _bulk_preview(**overrides):
    preview = {
        "match_count": 12, "change_count": 10, "transaction_ids": list(range(1, 13)),
        "sample": [_txn(id=1, merchant="Uber")], "add_tags": [{"name": "travel", "count": 10, "new": True}],
        "remove_tags": [], "category_count": 0, "merchant_count": 0, "account_count": 0,
        "linked_transfer_count": 0, "unlink_count": 0, "total": "-120.00", "currency": "EUR",
    }
    preview.update(overrides)
    return preview


class TestBulkEditPreview:
    def _fake_get(self):
        async def fake(path, params=None):
            return {
                "/finance/categories": [_category(id=3, name="Transport")],
                "/finance/accounts": [_account(id=1, name="Checking"), _account(id=2, name="Savings")],
                "/finance/currencies": [{"code": "EUR", "symbol": "€"}],
            }.get(path, [])
        return fake

    def _post(self, client, filters_qs="search=uber", changes=None):
        return client.post("/finance/transactions/bulk-edit/preview", json={
            "filters_qs": filters_qs, "changes": changes or {"add_tags": ["travel"]},
        })

    def test_forwards_every_filter_the_list_shows(self, client, mock_api):
        # The old bulk move only forwarded type/category/merchant/dates and dropped the rest.
        mock_api["get"].side_effect = self._fake_get()
        mock_api["post"].return_value = _bulk_preview()

        self._post(client, "search=uber&tags=work&tags=car&tags_mode=any&min_amount=5&max_amount=50"
                           "&uncategorized=true&unconfirmed_transfer=true&account_id=1&sort=amount_desc&offset=40")

        payload = mock_api["post"].call_args.kwargs["json"]
        assert mock_api["post"].call_args.args[0] == "/finance/transactions/bulk-edit/preview"
        assert payload["filters"] == {
            "search": "uber", "tags": ["work", "car"], "tags_mode": "any", "min_amount": "5", "max_amount": "50",
            "uncategorized": "true", "unconfirmed_transfer": "true", "account_id": "1",
        }
        assert payload["changes"] == {"add_tags": ["travel"]}

    def test_renders_counts_sample_and_see_all_link(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get()
        mock_api["post"].return_value = _bulk_preview()

        html = self._post(client, "search=uber&offset=20&sort=amount_desc").text

        assert "<span class=\"font-semibold\">12</span> transactions match" in html
        assert "to 10" in html and "(new tag)" in html
        assert "2 already match" in html
        assert "Uber" in html and "openTransactionDetailModal" in html
        assert 'href="/finance/transactions?search=uber"' in html and "See all 12" in html
        assert '<script type="application/json" id="bulk-edit-ids">[1, 2, 3' in html
        assert "Apply to 10" in html
        assert "total -€120.00" in html

    def test_names_the_category_and_account_and_warns_about_links(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get()
        mock_api["post"].return_value = _bulk_preview(add_tags=[], category_count=4, account_count=12, unlink_count=2)

        html = self._post(client, "account_id=1", {"category_id": 3, "account_id": 2}).text

        assert "Set category <span class=\"font-medium\">Transport</span> on 4" in html
        assert "Move 12 to <span class=\"font-medium\">Savings</span>" in html
        assert "breaks 2 confirmed transfer links" in html

    def test_nothing_to_change_disables_apply(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get()
        mock_api["post"].return_value = _bulk_preview(change_count=0, add_tags=[{"name": "travel", "count": 0, "new": False}])

        html = self._post(client).text

        assert "Nothing would change" in html
        assert "disabled" in html.split('id="bulk-edit-apply-btn"')[1].split(">")[0]

    def test_relays_the_backend_error(self, client, mock_api):
        request = httpx.Request("POST", "http://backend/finance/transactions/bulk-edit/preview")
        response = httpx.Response(400, json={"detail": "Set at least one filter first"}, request=request)
        mock_api["post"].side_effect = httpx.HTTPStatusError("Bad Request", request=request, response=response)

        resp = self._post(client, "")

        assert resp.status_code == 422 and "Set at least one filter first" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.post("/finance/transactions/bulk-edit/preview", json={}, follow_redirects=False)
        assert resp.status_code == 302 and resp.headers["location"].startswith("/login")


class TestBulkEditApplyAndRevert:
    def test_apply_forwards_ids_and_changes(self, client, mock_api):
        mock_api["post"].return_value = {"changed_count": 2, "unlink_count": 0, "revert": []}

        resp = client.post("/finance/transactions/bulk-edit", json={
            "transaction_ids": [1, 2], "changes": {"merchant": "Uber"}, "extra": "dropped",
        })

        assert resp.status_code == 200 and resp.json()["changed_count"] == 2
        mock_api["post"].assert_awaited_once_with(
            "/finance/transactions/bulk-edit", json={"transaction_ids": [1, 2], "changes": {"merchant": "Uber"}},
        )

    def test_apply_relays_errors_as_json(self, client, mock_api):
        request = httpx.Request("POST", "http://backend/finance/transactions/bulk-edit")
        response = httpx.Response(400, json={"detail": "Account 9 not found"}, request=request)
        mock_api["post"].side_effect = httpx.HTTPStatusError("Bad Request", request=request, response=response)

        resp = client.post("/finance/transactions/bulk-edit", json={"transaction_ids": [1], "changes": {"account_id": 9}})

        assert resp.status_code == 400 and resp.json()["error"] == "Account 9 not found"

    def test_revert_forwards_the_items(self, client, mock_api):
        mock_api["post"].return_value = {"reverted_count": 1}
        items = [{"id": 1, "restore": ["category"], "category_id": None}]

        resp = client.post("/finance/transactions/bulk-edit/revert", json={"items": items})

        assert resp.json() == {"reverted_count": 1}
        mock_api["post"].assert_awaited_once_with("/finance/transactions/bulk-edit/revert", json={"items": items})


class TestTransferCandidates:
    def _http_status_error(self, detail: str) -> httpx.HTTPStatusError:
        request = httpx.Request("GET", "http://backend/finance/transactions/1/transfer-candidates")
        response = httpx.Response(400, json={"detail": detail}, request=request)
        return httpx.HTTPStatusError("Bad Request", request=request, response=response)

    def test_returns_candidates_with_account_names(self, client, mock_api):
        mock_api["get"].side_effect = [
            [{
                "id": 2, "account_id": 5, "date": "2026-06-12T10:00:00", "description": "Top-up",
                "merchant": None, "bank_description": None, "amount": "50.00", "currency": "EUR",
                "amount_eur": "50.00", "type": "transfer", "note": None, "source": None,
            }],
            [_account(id=5, name="Card")],
            {"type": "expense", "counterpart_account_id": None, "counterpart_transaction_id": None},
        ]

        resp = client.get("/finance/transactions/1/transfer-candidates")

        assert resp.status_code == 200
        data = resp.json()
        assert data["candidates"] == [{
            "id": 2, "account_name": "Card", "date": "2026-06-12T10:00:00", "description": "Top-up",
            "amount": "50.00", "currency": "EUR", "amount_eur": "50.00", "type": "transfer",
            "bank_description": None, "merchant": None, "note": None, "source": None,
            "plan_original_amount": None,
        }]
        assert data["can_auto_mirror"] is False

    def test_falls_back_to_merchant_then_bank_description(self, client, mock_api):
        mock_api["get"].side_effect = [
            [{"id": 2, "account_id": 5, "date": "2026-06-12T10:00:00", "description": None, "merchant": None, "bank_description": "APPLE PAY TOPUP"}],
            [_account(id=5, name="Card")],
            {"type": "expense", "counterpart_account_id": None, "counterpart_transaction_id": None},
        ]

        resp = client.get("/finance/transactions/1/transfer-candidates")

        assert resp.json()["candidates"][0]["description"] == "APPLE PAY TOPUP"

    def test_passes_through_plan_original_amount(self, client, mock_api):
        """An installment-plan anchor candidate's own amount is always 0.00 -- the
        backend surfaces the plan's real original_amount separately so the modal can
        show it instead of a misleading 0.00."""
        mock_api["get"].side_effect = [
            [{
                "id": 2, "account_id": 5, "date": "2026-06-01T00:00:00", "description": "Revolut top-up",
                "merchant": None, "bank_description": None, "amount": "0.00", "currency": "EUR",
                "amount_eur": None, "type": "expense", "note": "Placeholder", "source": None,
                "plan_original_amount": "-100.00",
            }],
            [_account(id=5, name="Card")],
            {"type": "income", "counterpart_account_id": None, "counterpart_transaction_id": None},
        ]

        resp = client.get("/finance/transactions/1/transfer-candidates")

        assert resp.json()["candidates"][0]["plan_original_amount"] == "-100.00"

    def test_returns_empty_list_on_backend_error(self, client, mock_api):
        mock_api["get"].side_effect = [
            self._http_status_error("boom"),
            [_account()],
            {"type": "expense", "counterpart_account_id": None, "counterpart_transaction_id": None},
        ]

        resp = client.get("/finance/transactions/1/transfer-candidates")

        assert resp.status_code == 200
        assert resp.json()["candidates"] == []

    def test_can_auto_mirror_true_when_counterpart_account_auto_mirrors(self, client, mock_api):
        mock_api["get"].side_effect = [
            [],
            [_full_account(id=5, name="PoupUP", auto_mirror_transfers=True)],
            {"type": "transfer", "counterpart_account_id": 5, "counterpart_transaction_id": None},
        ]

        resp = client.get("/finance/transactions/1/transfer-candidates")

        assert resp.json()["can_auto_mirror"] is True

    def test_can_auto_mirror_false_when_already_linked(self, client, mock_api):
        mock_api["get"].side_effect = [
            [],
            [_full_account(id=5, name="PoupUP", auto_mirror_transfers=True)],
            {"type": "transfer", "counterpart_account_id": 5, "counterpart_transaction_id": 9},
        ]

        resp = client.get("/finance/transactions/1/transfer-candidates")

        assert resp.json()["can_auto_mirror"] is False

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/transactions/1/transfer-candidates", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestSearchLinkCandidates:
    def test_returns_matching_candidates_with_account_names(self, client, mock_api):
        mock_api["get"].side_effect = [
            [{
                "id": 2, "account_id": 5, "date": "2026-06-01T00:00:00", "description": "Revolut top-up",
                "merchant": None, "bank_description": None, "amount": "0.00", "currency": "EUR",
                "amount_eur": None, "type": "expense", "note": "Placeholder", "source": None,
                "plan_original_amount": "-100.00",
            }],
            [_account(id=5, name="Card")],
        ]

        resp = client.get("/finance/transactions/1/search-link-candidates", params={"q": "Revolut"})

        assert resp.status_code == 200
        data = resp.json()
        assert data["candidates"] == [{
            "id": 2, "account_name": "Card", "date": "2026-06-01T00:00:00", "description": "Revolut top-up",
            "amount": "0.00", "currency": "EUR", "amount_eur": None, "type": "expense",
            "bank_description": None, "merchant": None, "note": "Placeholder", "source": None,
            "plan_original_amount": "-100.00",
        }]

    def test_blank_query_returns_empty_without_calling_backend(self, client, mock_api):
        resp = client.get("/finance/transactions/1/search-link-candidates", params={"q": "  "})

        assert resp.status_code == 200
        assert resp.json()["candidates"] == []
        mock_api["get"].assert_not_called()

    def test_returns_empty_list_on_backend_error(self, client, mock_api):
        request = httpx.Request("GET", "http://backend/finance/transactions/1/search-link-candidates")
        response = httpx.Response(400, json={"detail": "boom"}, request=request)
        mock_api["get"].side_effect = [
            httpx.HTTPStatusError("Bad Request", request=request, response=response),
            [_account()],
        ]

        resp = client.get("/finance/transactions/1/search-link-candidates", params={"q": "Revolut"})

        assert resp.status_code == 200
        assert resp.json()["candidates"] == []

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get(
            "/finance/transactions/1/search-link-candidates", params={"q": "Revolut"}, follow_redirects=False
        )
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestLinkTransfer:
    def test_forwards_counterpart_id(self, client, mock_api):
        mock_api["post"].return_value = {}

        resp = client.post(
            "/finance/transactions/1/link-transfer",
            json={"counterpart_transaction_id": "2"},
        )

        assert resp.status_code == 200
        assert mock_api["post"].call_args.args[0] == "/finance/transactions/1/link-transfer"
        assert mock_api["post"].call_args.kwargs["json"] == {"counterpart_transaction_id": 2}

    def test_surfaces_api_error_detail(self, client, mock_api):
        request = httpx.Request("POST", "http://backend/finance/transactions/1/link-transfer")
        response = httpx.Response(400, json={"detail": "Amounts do not match"}, request=request)
        mock_api["post"].side_effect = httpx.HTTPStatusError("Bad Request", request=request, response=response)

        resp = client.post(
            "/finance/transactions/1/link-transfer",
            json={"counterpart_transaction_id": "2"},
        )

        assert resp.status_code == 422
        assert "Amounts do not match" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.post(
            "/finance/transactions/1/link-transfer",
            json={"counterpart_transaction_id": "2"},
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestAutoMirrorTransfer:
    def test_forwards_to_backend(self, client, mock_api):
        mock_api["post"].return_value = {}

        resp = client.post("/finance/transactions/1/auto-mirror-transfer")

        assert resp.status_code == 200
        assert mock_api["post"].call_args.args[0] == "/finance/transactions/1/auto-mirror-transfer"

    def test_surfaces_api_error_detail(self, client, mock_api):
        request = httpx.Request("POST", "http://backend/finance/transactions/1/auto-mirror-transfer")
        response = httpx.Response(
            400, json={"detail": "Counterpart account does not auto-mirror transfers"}, request=request
        )
        mock_api["post"].side_effect = httpx.HTTPStatusError("Bad Request", request=request, response=response)

        resp = client.post("/finance/transactions/1/auto-mirror-transfer")

        assert resp.status_code == 422
        assert "Counterpart account does not auto-mirror transfers" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.post(
            "/finance/transactions/1/auto-mirror-transfer", follow_redirects=False
        )
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestTransactionsPageBulkEditButton:
    def test_present_but_hidden_without_filters_so_a_filter_change_can_show_it(self, client, mock_api):
        # The old "Move to account" button was only rendered when the page loaded with an
        # account filter, so picking one without a reload never showed it.
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        html = client.get("/finance/transactions").text

        assert 'id="txn-bulk-edit-btn"' in html
        assert "hidden" in html.split('id="txn-bulk-edit-btn"')[1].split(">")[0]
        assert 'getElementById("txn-bulk-edit-btn").classList.toggle("hidden", !_hasTxnFilters())' in html

    def test_visible_when_the_page_loads_with_a_filter(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [], [], [], [], []]

        html = client.get("/finance/transactions?search=uber").text

        assert "hidden" not in html.split('id="txn-bulk-edit-btn"')[1].split(">")[0]

    def test_old_move_button_is_gone(self, client, mock_api):
        mock_api["get"].side_effect = [[], None, [_account()], [], [], [], []]

        html = client.get("/finance/transactions?account_id=1").text

        assert "Move to account…" not in html and "bulk-move" not in html


def _budget_target(category_id=1, amount="300.00"):
    return {
        "id": category_id, "category_id": category_id, "amount": amount,
        "effective_from": "2026-07-01T00:00:00", "effective_to": None,
    }


def _budget_status(category_id=1, category_name="Groceries", limit_amount="300.00", spent="120.00"):
    return {
        "category_id": category_id, "category_name": category_name,
        "year_month": "2026-07-01", "limit_amount": limit_amount, "spent": spent,
    }


class TestBudgetsPage:
    def _fake_get(self, targets=None):
        targets = targets if targets is not None else [_budget_target()]

        async def fake(path, params=None):
            if path == "/finance/categories":
                return [_category(id=1, name="Groceries")]
            if path == "/finance/budgets/targets":
                return targets
            if path == "/finance/currencies":
                return [{"code": "EUR", "symbol": "€", "name": "Euro"}]
            if path == "/finance/budgets/averages":
                return [{"category_id": 1, "category_name": "Groceries", "average": "150.00", "months": 3}]
            return []
        return fake

    def test_shows_average_suggestion_per_category(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get()

        resp = client.get("/finance/budgets")

        assert 'data-average="150.00"' in resp.text
        assert "avg €150.00" in resp.text

    def test_renders_totals_row_for_averages_and_limits(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get()

        resp = client.get("/finance/budgets")

        assert 'id="budget-total-average"' in resp.text
        assert 'id="budget-total-limits"' in resp.text

    def test_page_still_renders_when_averages_fail(self, client, mock_api):
        import httpx
        base = self._fake_get()

        async def fake(path, params=None):
            if path == "/finance/budgets/averages":
                raise httpx.HTTPError("boom")
            return await base(path, params)
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets")

        assert resp.status_code == 200
        assert "Groceries" in resp.text
        assert "data-average" not in resp.text

    def test_renders_targets(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get()

        resp = client.get("/finance/budgets")

        assert resp.status_code == 200
        assert "Groceries" in resp.text
        assert 'value="300.00"' in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/budgets", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestSetBudgetTargets:
    def _fake_get(self):
        async def fake(path, params=None):
            if path == "/finance/categories":
                return [_category(id=1, name="Groceries")]
            if path == "/finance/budgets/targets":
                return [_budget_target(amount="350.00")]
            if path == "/finance/currencies":
                return [{"code": "EUR", "symbol": "€", "name": "Euro"}]
            return []
        return fake

    def test_saves_and_returns_updated_list(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get()
        mock_api["put"].return_value = [_budget_target(amount="350.00")]

        resp = client.put(
            "/finance/budgets/targets",
            json={"targets": [{"category_id": 1, "amount": "350.00"}]},
        )

        assert resp.status_code == 200
        mock_api["put"].assert_awaited_once_with(
            "/finance/budgets/targets", json={"targets": [{"category_id": 1, "amount": "350.00"}]}
        )
        assert 'value="350.00"' in resp.text

    def test_invalid_payload_returns_422(self, client, mock_api):
        resp = client.put("/finance/budgets/targets", json={"nope": []})
        assert resp.status_code == 422

    def test_upstream_failure_returns_422(self, client, mock_api):
        mock_api["put"].side_effect = httpx.HTTPError("boom")

        resp = client.put("/finance/budgets/targets", json={"targets": []})

        assert resp.status_code == 422

    def test_requires_authentication(self, anon_client):
        resp = anon_client.put("/finance/budgets/targets", json={"targets": []}, follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestBudgetsOverviewPage:
    def _fake_get(self, status):
        async def fake(path, params=None):
            if path == "/finance/budgets/status":
                return status
            if path == "/finance/budgets/current-period":
                if params and params.get("year_month") == "2026-01":
                    return {"year_month": "2026-01", "from_date": "2026-01-25", "to_date": "2026-02-24"}
                return {"year_month": "2026-07", "from_date": "2026-07-25", "to_date": "2026-08-24"}
            if path == "/finance/currencies":
                return [{"code": "EUR", "symbol": "€", "name": "Euro"}]
            return []
        return fake

    def test_lists_spent_vs_planned_per_category_most_over_first(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([
            _budget_status(category_id=1, category_name="Groceries", limit_amount="300.00", spent="120.00"),
            _budget_status(category_id=2, category_name="Dining", limit_amount="50.00", spent="80.00"),
        ])

        resp = client.get("/finance/budgets/overview")

        assert resp.status_code == 200
        assert resp.text.index("Dining") < resp.text.index("Groceries")
        assert "€120.00 of €300.00" in resp.text
        assert "€30.00 over" in resp.text
        assert "€180.00 left" in resp.text
        assert "€200.00 of €350.00" in resp.text
        assert 'href="/finance/budgets"' in resp.text
        assert 'href="/finance/budgets/history"' in resp.text

    def test_header_shows_cycle_date_range(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])

        resp = client.get("/finance/budgets/overview")

        assert "25 Jul – 24 Aug 2026" in resp.text

    def test_requested_month_shows_its_own_range(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])

        resp = client.get("/finance/budgets/overview?year_month=2026-01")

        assert "25 Jan – 24 Feb 2026" in resp.text

    def test_falls_back_to_label_when_period_unavailable(self, client, mock_api):
        base = self._fake_get([])

        async def fake(path, params=None):
            if path == "/finance/budgets/current-period":
                raise httpx.HTTPError("boom")
            return await base(path, params)
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/overview?year_month=2026-01")

        assert resp.status_code == 200
        assert "2026-01" in resp.text

    def test_month_navigation_and_requested_month(self, client, mock_api):
        calls = []
        base = self._fake_get([])

        async def fake(path, params=None):
            calls.append((path, params))
            return await base(path, params)
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/overview?year_month=2026-01")

        assert ("/finance/budgets/status", {"year_month": "2026-01"}) in calls
        assert "year_month=2025-12" in resp.text
        assert "year_month=2026-02" in resp.text

    def test_chart_compares_budget_with_twelve_month_average(self, client, mock_api):
        base = self._fake_get([
            _budget_status(category_id=1, category_name="Groceries", limit_amount="300.00", spent="120.00"),
            _budget_status(category_id=2, category_name="Dining", limit_amount="50.00", spent="20.00"),
        ])

        async def fake(path, params=None):
            if path == "/finance/budgets/averages":
                return [{"category_id": 1, "category_name": "Groceries", "average": "250.00", "months": 12}]
            return await base(path, params)
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/overview")

        assert 'id="chart-budget-average"' in resp.text
        assert '"average":[0.0,250.0]' in resp.text.replace(" ", "")
        assert '"spent":[20.0,120.0]' in resp.text.replace(" ", "")

    def test_chart_hidden_when_averages_fail(self, client, mock_api):
        base = self._fake_get([_budget_status()])

        async def fake(path, params=None):
            if path == "/finance/budgets/averages":
                raise httpx.HTTPError("boom")
            return await base(path, params)
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/overview")

        assert resp.status_code == 200
        assert "chart-budget-average" not in resp.text

    def test_empty_state(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])

        resp = client.get("/finance/budgets/overview")

        assert "No tracked categories for this month" in resp.text

    def test_status_failure_renders_empty_state(self, client, mock_api):
        base = self._fake_get([])

        async def fake(path, params=None):
            if path == "/finance/budgets/status":
                raise httpx.HTTPError("boom")
            return await base(path, params)
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/overview")

        assert resp.status_code == 200
        assert "No tracked categories for this month" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/budgets/overview", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


def _history_cycle(year_month, range_from, range_to, items):
    return {"year_month": year_month, "from_date": range_from, "to_date": range_to, "items": items}


class TestBudgetsHistoryPage:
    def _fake_get(self, history):
        async def fake(path, params=None):
            if path == "/finance/budgets/history":
                return history
            if path == "/finance/currencies":
                return [{"code": "EUR", "symbol": "€", "name": "Euro"}]
            return []
        return fake

    def _history(self):
        return [
            _history_cycle("2026-10", "2026-10-25", "2026-11-24", [
                _budget_status(category_id=1, category_name="Groceries", limit_amount="350.00", spent="400.00"),
                _budget_status(category_id=2, category_name="Dining", limit_amount="50.00", spent="10.00"),
            ]),
            _history_cycle("2026-09", "2026-09-25", "2026-10-24", [
                _budget_status(category_id=1, category_name="Groceries", limit_amount="300.00", spent="120.00"),
            ]),
        ]

    def test_shows_each_cycles_budget_and_marks_changes(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(self._history())

        resp = client.get("/finance/budgets/history")

        assert resp.status_code == 200
        assert "25 Oct – 24 Nov 2026" in resp.text
        assert "25 Sep – 24 Oct 2026" in resp.text
        assert "€350.00" in resp.text and "€300.00" in resp.text
        assert resp.text.count("Budget changed from the previous cycle") == 1  # Groceries 300 -> 350
        assert "spent €400.00" in resp.text
        assert resp.text.index("Dining") < resp.text.index("Groceries")

    def test_cells_without_a_budget_in_a_cycle_are_blank(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(self._history())

        resp = client.get("/finance/budgets/history")

        assert "—" in resp.text  # Dining had no budget in the older cycle

    def test_is_read_only(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(self._history())

        resp = client.get("/finance/budgets/history")

        assert "<input" not in resp.text

    def test_requests_the_configured_number_of_cycles(self, client, mock_api):
        calls = []
        base = self._fake_get([])

        async def fake(path, params=None):
            calls.append((path, params))
            return await base(path, params)
        mock_api["get"].side_effect = fake

        client.get("/finance/budgets/history")

        assert ("/finance/budgets/history", {"cycles": 6}) in calls

    def test_empty_state_when_history_unavailable(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/budgets/history":
                raise httpx.HTTPError("boom")
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/history")

        assert resp.status_code == 200
        assert "No budget history yet" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/budgets/history", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestFinanceSettingsPage:
    def test_redirects_to_the_settings_page(self, client):
        resp = client.get("/finance/settings", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"] == "/settings#finance"

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/settings", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestCoveragePage:
    def _fake_get(self, accounts, coverage_by_account, last_transactions=None):
        async def fake(path, params=None):
            if path == "/finance/accounts":
                return accounts
            if path == "/finance/transactions/coverage":
                return coverage_by_account[params["account_id"]]
            if path == "/finance/transactions":
                last_transactions_by_account = last_transactions or {}
                txn = last_transactions_by_account.get(params["account_id"])
                return [txn] if txn else []
            return []
        return fake

    def test_renders_account_row_with_monthly_counts(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            accounts=[_account(id=1, name="Checking")],
            coverage_by_account={
                1: {
                    "items": [
                        {"period": "2026-05", "count": 10, "unmatched_transfer_count": 0},
                        {"period": "2026-06", "count": 4, "unmatched_transfer_count": 1},
                    ],
                    "from_date": "2026-05-01",
                    "to_date": "2026-08-21",
                    "group_by": "month",
                    "account_id": 1,
                }
            },
        )

        resp = client.get("/finance/coverage")

        assert resp.status_code == 200
        assert "Checking" in resp.text
        assert "2026-05" in resp.text
        assert "2026-06" in resp.text

    def test_shows_last_transaction_date_per_account(self, client, mock_api):
        last_date = date.today() - timedelta(days=20)
        mock_api["get"].side_effect = self._fake_get(
            accounts=[_account(id=1, name="Checking")],
            coverage_by_account={
                1: {
                    "items": [],
                    "from_date": "2026-05-01",
                    "to_date": date.today().isoformat(),
                    "group_by": "month",
                    "account_id": 1,
                }
            },
            last_transactions={
                1: {
                    "id": 99,
                    "date": f"{last_date.isoformat()}T00:00:00",
                    "description": "Some purchase",
                    "merchant": None,
                }
            },
        )

        resp = client.get("/finance/coverage")

        assert resp.status_code == 200
        assert last_date.isoformat() in resp.text
        assert "20d ago" in resp.text

    def test_no_transactions_shows_placeholder(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            accounts=[_account(id=1, name="Checking")],
            coverage_by_account={
                1: {
                    "items": [],
                    "from_date": "2026-08-01",
                    "to_date": "2026-08-21",
                    "group_by": "month",
                    "account_id": 1,
                }
            },
        )

        resp = client.get("/finance/coverage")

        assert resp.status_code == 200
        assert "—" in resp.text

    def test_account_id_passed_to_coverage_call(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            accounts=[_account(id=7, name="Revolut")],
            coverage_by_account={
                7: {
                    "items": [],
                    "from_date": "2026-08-01",
                    "to_date": "2026-08-21",
                    "group_by": "month",
                    "account_id": 7,
                }
            },
        )

        client.get("/finance/coverage")

        calls = mock_api["get"].call_args_list
        coverage_call = next(c for c in calls if c.args[0] == "/finance/transactions/coverage")
        assert coverage_call.kwargs["params"]["account_id"] == 7
        assert coverage_call.kwargs["params"]["group_by"] == "month"

    def test_no_active_accounts_shows_empty_state(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(accounts=[], coverage_by_account={})

        resp = client.get("/finance/coverage")

        assert resp.status_code == 200
        assert "No active accounts" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/coverage", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestCoverageDaysFragment:
    def test_renders_day_grid_for_month(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/transactions/coverage":
                assert params["from_date"] == "2026-06-01"
                assert params["to_date"] == "2026-06-30"
                return {
                    "items": [
                        {"period": "2026-06-05", "count": 2, "unmatched_transfer_count": 0},
                        {
                            "period": "2026-06-06",
                            "count": 0,
                            "unmatched_transfer_count": 1,
                            "unmatched_transfer_accounts": [{"id": 2, "name": "Wise EUR"}],
                        },
                    ],
                    "from_date": "2026-06-01",
                    "to_date": "2026-06-30",
                    "group_by": "day",
                    "account_id": 1,
                }
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/coverage/days?account_id=1&month=2026-06")

        assert resp.status_code == 200
        assert "2026-06-05: 2 transactions" in resp.text
        assert "1 unresolved transfer" in resp.text
        assert "likely missing from: Wise EUR" in resp.text
        assert 'href="/finance/transactions?account_id=1&from_date=2026-06-05&to_date=2026-06-05"' in resp.text

    def test_missing_params_renders_no_data(self, client, mock_api):
        resp = client.get("/finance/coverage/days")

        assert resp.status_code == 200
        assert "No data" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/coverage/days", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


def _tag_status(tag_id=5, tag_name="Travel", limit_amount="1500.00", spent="200.00", overlap_count=0):
    return {
        "tag_id": tag_id, "tag_name": tag_name, "year_month": "2026-07-01",
        "limit_amount": limit_amount, "spent": spent, "overlap_count": overlap_count,
    }


class TestTagBudgetsEditPage:
    def _fake_get(self, targets, overlap=0):
        async def fake(path, params=None):
            if path == "/finance/categories":
                return [_category(id=1, name="Groceries")]
            if path == "/finance/tags":
                return [{"id": 5, "name": "Travel"}, {"id": 6, "name": "Work"}]
            if path == "/finance/budgets/targets":
                return targets
            if path == "/finance/budgets/tag-status":
                return [_tag_status(overlap_count=overlap)]
            if path == "/finance/currencies":
                return [{"code": "EUR", "symbol": "€", "name": "Euro"}]
            return []
        return fake

    def test_tags_form_their_own_group_after_all_categories(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [_budget_target(), {"id": 9, "category_id": None, "tag_id": 5, "amount": "1500.00"}]
        )

        resp = client.get("/finance/budgets")

        assert "Tag budgets" in resp.text
        assert resp.text.index("Groceries") < resp.text.index("Tag budgets") < resp.text.index("Travel", resp.text.index("Tag budgets"))
        assert 'data-tag-id="5"' in resp.text and 'value="1500.00"' in resp.text

    def test_only_budgeted_tags_are_shown_others_wait_in_the_picker(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [{"id": 9, "category_id": None, "tag_id": 5, "amount": "1500.00"}]
        )

        resp = client.get("/finance/budgets")

        travel_row = resp.text[resp.text.index('data-tag-id="5" data-tag-name="Travel"') - 400:][:400]
        work_row = resp.text[resp.text.index('data-tag-id="6" data-tag-name="Work"') - 400:][:400]
        assert " hidden" not in travel_row.split("data-tag-id")[0].split('class="')[-1]
        assert " hidden" in work_row.split("data-tag-id")[0].split('class="')[-1]
        assert 'id="budget-tag-picker"' in resp.text
        assert "removeTagBudget(this)" in resp.text

    def test_category_inputs_ignore_tag_targets(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get(
            [{"id": 9, "category_id": None, "tag_id": 5, "amount": "1500.00"}]
        )

        resp = client.get("/finance/budgets")

        category_input = resp.text[resp.text.index('data-category-id="1"'):][:300]
        assert 'value=""' in category_input

    def test_warns_when_transactions_overlap_an_older_tag_budget(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([], overlap=2)

        resp = client.get("/finance/budgets")

        assert "2 transactions this month also in an older tag budget" in resp.text

    def test_save_forwards_tag_targets_only_when_present(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])
        mock_api["put"].return_value = []

        client.put(
            "/finance/budgets/targets",
            json={"targets": [], "tag_targets": [{"tag_id": 5, "amount": 1500}]},
        )

        mock_api["put"].assert_awaited_once_with(
            "/finance/budgets/targets", json={"targets": [], "tag_targets": [{"tag_id": 5, "amount": 1500}]}
        )


class TestTagBudgetsInOverviewAndHistory:
    def test_overview_lists_tag_budgets_in_their_own_group_and_totals_include_them(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/budgets/status":
                return [_budget_status(category_id=1, category_name="Groceries", limit_amount="300.00", spent="120.00")]
            if path == "/finance/budgets/tag-status":
                return [_tag_status(overlap_count=1)]
            if path == "/finance/budgets/current-period":
                return {"year_month": "2026-07", "from_date": "2026-07-25", "to_date": "2026-08-24"}
            if path == "/finance/currencies":
                return [{"code": "EUR", "symbol": "€", "name": "Euro"}]
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/overview")

        assert resp.text.index("Groceries") < resp.text.index(">Tags<") < resp.text.index("Travel", resp.text.index(">Tags<"))
        assert "€200.00 of €1,500.00" in resp.text
        assert "€320.00 of €1,800.00" in resp.text  # total spans categories and tags
        assert "1 counted in an older tag budget" in resp.text

    def test_overview_with_only_tag_budgets_still_renders_them(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/budgets/tag-status":
                return [_tag_status()]
            if path == "/finance/budgets/current-period":
                return {"year_month": "2026-07", "from_date": "2026-07-25", "to_date": "2026-08-24"}
            if path == "/finance/currencies":
                return [{"code": "EUR", "symbol": "€", "name": "Euro"}]
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/overview")

        assert "Travel" in resp.text
        assert "No tracked categories" not in resp.text

    def test_history_shows_tag_group_with_tag_label_and_totals(self, client, mock_api):
        history = [
            {
                "year_month": "2026-10", "from_date": "2026-10-25", "to_date": "2026-11-24",
                "items": [_budget_status(category_id=1, category_name="Groceries", limit_amount="300.00", spent="100.00")],
                "tag_items": [_tag_status(limit_amount="1500.00", spent="200.00")],
            },
        ]

        async def fake(path, params=None):
            if path == "/finance/budgets/history":
                return history
            if path == "/finance/currencies":
                return [{"code": "EUR", "symbol": "€", "name": "Euro"}]
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/history")

        assert resp.text.index("Groceries") < resp.text.index(">Tags<") < resp.text.index("Travel", resp.text.index(">Tags<"))
        assert "€1,800.00" in resp.text
        assert "spent €300.00" in resp.text

    def test_history_without_tag_items_is_unchanged(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/budgets/history":
                return [{
                    "year_month": "2026-10", "from_date": "2026-10-25", "to_date": "2026-11-24",
                    "items": [_budget_status()],
                }]
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/budgets/history")

        assert resp.status_code == 200
        assert ">Tags<" not in resp.text


class TestTagBudgetsOnDashboardAndInsights:
    def test_dashboard_remaining_includes_tag_budgets(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/accounts":
                return [{"id": 1, "name": "Checking", "currency": "EUR"}]
            if path == "/finance/budgets/status":
                return [_budget_status(limit_amount="300.00", spent="100.00")]
            if path == "/finance/budgets/tag-status":
                return [_tag_status(limit_amount="1000.00", spent="400.00")]
            if path == "/finance/currencies":
                return [{"code": "EUR", "symbol": "€", "name": "Euro"}]
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/")

        assert "€800.00" in resp.text  # (300 - 100) + (1000 - 400)
        assert "across 2 budgets" in resp.text

    def test_dashboard_skips_tag_budgets_outside_eur(self, client, mock_api):
        calls = []

        async def fake(path, params=None):
            calls.append(path)
            if path == "/finance/accounts":
                return [{"id": 1, "name": "Checking", "currency": "EUR"}]
            return []
        mock_api["get"].side_effect = fake

        client.get("/finance/?currency=BRL")

        assert "/finance/budgets/tag-status" not in calls

    def test_insights_budget_chart_labels_tag_budgets(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/accounts":
                return [{"id": 1, "name": "Checking", "currency": "EUR"}]
            if path == "/finance/budgets/status":
                return [_budget_status(category_name="Groceries")]
            if path == "/finance/budgets/tag-status":
                return [_tag_status()]
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/insights")

        assert "Travel (tag)" in resp.text


class TestTagNames:
    def test_returns_all_tag_names_sorted_ignoring_case(self, client, mock_api):
        async def fake(path, params=None):
            return [{"id": 1, "name": "work"}, {"id": 2, "name": "Travel"}] if path == "/finance/tags" else []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/tags/names")

        assert resp.json() == ["Travel", "work"]

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/tags/names", follow_redirects=False)
        assert resp.status_code == 302


class TestBudgetedTagNames:
    def test_returns_names_of_tags_with_a_budget(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/budgets/targets":
                return [_budget_target(), {"id": 9, "category_id": None, "tag_id": 5, "amount": "10"}]
            if path == "/finance/tags":
                return [{"id": 5, "name": "Travel"}, {"id": 6, "name": "Work"}]
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/tags/budgeted")

        assert resp.json() == ["Travel"]

    def test_empty_when_no_tag_budgets(self, client, mock_api):
        async def fake(path, params=None):
            return [_budget_target()]
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/tags/budgeted")

        assert resp.json() == []

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/tags/budgeted", follow_redirects=False)
        assert resp.status_code == 302


class TestDashboardDialogs:
    def test_new_transaction_form_sits_in_its_dialog(self, client, mock_api):
        """The form must be inside <dialog id="new-txn-modal">: without the tag it renders at the page bottom and the button fails."""
        mock_api["get"].return_value = []

        resp = client.get("/finance/")

        assert resp.status_code == 200
        dialog = resp.text.index('<dialog id="new-txn-modal"')
        assert dialog < resp.text.index('id="new-txn-form"') < resp.text.index("</dialog>", dialog)



def _by_tag(n=2):
    names = ["travel", "rome", "work", "gifts", "health", "kids", "car"][:n]
    return {
        "items": [
            {"tag_id": i + 1, "tag_name": name, "total": f"{100 - i * 10}.00", "transaction_count": 5 - min(i, 4),
             "share_pct": float(50 - i * 5)}
            for i, name in enumerate(names)
        ],
        "total_spend": "200.00", "tagged_total": "150.00", "untagged_total": "50.00", "untagged_count": 2,
        "from_date": "2026-06-01", "to_date": "2026-06-30", "currency": "EUR",
    }


def _pair(a_id=1, a="travel", b_id=2, b="rome", count=3, b_with_a=100.0, lift=2.0):
    return {
        "tag_a_id": a_id, "tag_a": a, "tag_b_id": b_id, "tag_b": b, "transaction_count": count, "total": "90.00",
        "a_with_b_pct": 60.0, "b_with_a_pct": b_with_a, "overlap_pct": 60.0, "lift": lift,
    }


def _pairs(*items):
    return {"items": list(items), "from_date": "2026-06-01", "to_date": "2026-06-30", "currency": "EUR"}


class TestTopTags:
    def _fake_get(self, calls, **responses):
        async def fake(path, params=None):
            calls.append((path, params or {}))
            if path == "/finance/accounts":
                return [{"id": 1, "name": "Checking", "currency": "EUR"}]
            return responses.get(path, [])
        return fake

    def test_dashboard_lists_top_five_tags_linking_to_their_expenses(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([], **{"/finance/transactions/by-tag": _by_tag(7)})

        resp = client.get("/finance/?period=this month")

        assert "Top tags" in resp.text
        assert (
            'href="/finance/transactions?type=expense&amp;tags=travel&amp;from_date=2026-06-01'
            '&amp;to_date=2026-06-30&amp;currency=EUR"'
        ) in resp.text
        assert ">health</a>" in resp.text and ">kids</a>" not in resp.text
        assert "See all 7" in resp.text
        assert 'href="/finance/insights/tags?period=this+month&currency=EUR"' in resp.text

    def test_dashboard_hides_the_card_without_tagged_spend(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])

        resp = client.get("/finance/")

        assert "Top tags" not in resp.text

    def test_insights_charts_top_tags_and_their_trend(self, client, mock_api):
        calls = []
        mock_api["get"].side_effect = self._fake_get(calls, **{
            "/finance/transactions/by-tag": _by_tag(3),
            "/finance/transactions/by-tag/over-time": {
                "periods": ["2026-06-01"],
                "series": [{"tag_id": 1, "tag_name": "travel", "total": "100.00",
                            "points": [{"period": "2026-06-01", "total": "100.00"}]}],
            },
        })

        resp = client.get("/finance/insights?period=this month")

        assert 'id="chart-top-tags"' in resp.text
        assert 'id="chart-top-tags-time"' in resp.text
        over_time = next(p for path, p in calls if path == "/finance/transactions/by-tag/over-time")
        assert over_time["top_n"] == 5
        assert over_time["period"] == "this month"
        assert "No expense in this range carries two tags at once." in resp.text

    def test_insights_shows_pairs_and_overlap_grid(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([], **{
            "/finance/transactions/by-tag": _by_tag(3),
            "/finance/transactions/tag-pairs": _pairs(_pair(), _pair(a_id=1, b_id=3, b="work", count=1, b_with_a=50.0)),
        })

        resp = client.get("/finance/insights")

        assert "Tags that go together" in resp.text
        assert "rome always comes with travel" in resp.text
        assert "50.0% of work is also travel" in resp.text
        assert 'aria-label="Shared expenses between the top tags"' in resp.text
        assert "tags=travel&amp;tags=rome" in resp.text

    def test_insights_caps_pairs_at_five_with_see_all(self, client, mock_api):
        pairs = [_pair(a_id=1, b_id=10 + i, b=f"t{i}") for i in range(7)]
        mock_api["get"].side_effect = self._fake_get([], **{
            "/finance/transactions/by-tag": _by_tag(2),
            "/finance/transactions/tag-pairs": _pairs(*pairs),
        })

        resp = client.get("/finance/insights")

        assert "travel + t4" in resp.text and "travel + t5" not in resp.text
        assert "See all 7" in resp.text

    def test_insights_skips_top_tags_without_tagged_spend(self, client, mock_api):
        mock_api["get"].side_effect = self._fake_get([])

        resp = client.get("/finance/insights")

        assert 'id="top-tags"' not in resp.text

    def test_tags_page_lists_every_tag_and_pair(self, client, mock_api):
        calls = []
        pairs = [_pair(a_id=1, b_id=10 + i, b=f"t{i}") for i in range(7)]
        mock_api["get"].side_effect = self._fake_get(calls, **{
            "/finance/transactions/by-tag": _by_tag(7),
            "/finance/transactions/tag-pairs": _pairs(*pairs),
        })

        resp = client.get("/finance/insights/tags?period=this year&currency=EUR")

        assert resp.status_code == 200
        assert ">car</a>" in resp.text
        assert "travel + t6" in resp.text
        by_tag = next(p for path, p in calls if path == "/finance/transactions/by-tag")
        assert by_tag == {"period": "this year", "currency": "EUR"}
        assert 'href="/finance/insights/tags?period=this quarter' in resp.text

    def test_tags_page_survives_a_failing_backend(self, client, mock_api):
        async def fake(path, params=None):
            raise httpx.ConnectError("boom")
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/insights/tags")

        assert resp.status_code == 200
        assert "No tagged expenses in this range." in resp.text

    def test_tags_page_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/insights/tags", follow_redirects=False)

        assert resp.status_code == 302


class TestTagOverlapMatrix:
    def test_cells_are_symmetric_with_counts_on_the_diagonal(self):
        from app.routes.finance import _tag_overlap_matrix

        tags = [{"tag_id": 1, "tag_name": "travel", "transaction_count": 5},
                {"tag_id": 2, "tag_name": "rome", "transaction_count": 3},
                {"tag_id": 3, "tag_name": "work", "transaction_count": 2}]
        pairs = [{**_pair(a_id=1, b_id=2), "link": "/x"}]

        rows = _tag_overlap_matrix(tags, pairs)

        assert rows[0]["cells"][0] == {"self": True, "count": 5}
        assert rows[0]["cells"][1]["count"] == rows[1]["cells"][0]["count"] == 3
        assert rows[0]["cells"][2] == {"self": False, "count": 0, "overlap_pct": 0, "link": None}


class TestTopTagsChartOrder:
    def test_bars_keep_the_spend_order_not_alphabetical(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/transactions/by-tag":
                return _by_tag(3)  # travel, rome, work: biggest first
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/insights")

        assert '"labels": ["travel", "rome", "work"]' in resp.text


class TestInsightsChartOrder:
    def test_category_and_account_charts_keep_the_spend_order(self, client, mock_api):
        async def fake(path, params=None):
            if path == "/finance/transactions/by-category":
                return {"items": [
                    {"category_id": 2, "category_name": "Restaurant", "total": "80.00", "transaction_count": 2},
                    {"category_id": 1, "category_name": "Groceries", "total": "10.00", "transaction_count": 1},
                ]}
            if path == "/finance/transactions/by-account":
                return {"items": [{"account_name": "Wise", "total": "50.00"}, {"account_name": "Bank", "total": "5.00"}]}
            return []
        mock_api["get"].side_effect = fake

        resp = client.get("/finance/insights")

        assert '{"Restaurant": 80.0, "Groceries": 10.0}' in resp.text
        assert '{"Wise": 50.0, "Bank": 5.0}' in resp.text
