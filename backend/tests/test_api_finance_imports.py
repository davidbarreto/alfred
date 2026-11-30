import pytest
from datetime import date, datetime
from decimal import Decimal
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, MagicMock

from app.features.finance.imports.schemas import (
    CurrencyCandidateAccount,
    CurrencyDetection,
    DetectCurrenciesResponse,
    ImportBatchRead,
    ImportCommitBatchResult,
    ImportCommitGroupedResponse,
    ImportCommitResponse,
    ImportCurrencyGroup,
    ImportPreviewGroupedResponse,
    ImportPreviewResponse,
    ImportPreviewRow,
    ImportRuleRead,
    InvalidImportRuleError,
)
from app.features.finance.imports.service import InvalidGroupedImportError

AUTH = {"Authorization": "Bearer test-api-token"}


def _preview_row(**kwargs):
    defaults = dict(
        date_posted=date(2026, 6, 1),
        date_value=date(2026, 6, 1),
        bank_description="COMPRA 8597 PINGO DOCE CONTACTLESS",
        amount=Decimal("-23.17"),
        balance_after=Decimal("471.09"),
        type="expense",
        status="new",
        deduplication_hash="abc123",
        category_id=10,
        category_name="Groceries",
        suggestion_source="rule_auto",
    )
    defaults.update(kwargs)
    return ImportPreviewRow(**defaults)


def _preview_response():
    return ImportPreviewResponse(
        provider="activobank",
        account_id=1,
        source_file="mov.csv",
        currency="EUR",
        account_number="456",
        period_start=date(2026, 6, 1),
        period_end=date(2026, 6, 30),
        closing_balance=Decimal("2539.65"),
        rows=[_preview_row()],
        new_count=1,
        duplicate_count=0,
        needs_review_count=0,
    )


def _batch_read(**kwargs):
    defaults = dict(
        id=7,
        account_id=1,
        provider="activobank",
        source_file="mov.csv",
        period_start=date(2026, 6, 1),
        period_end=date(2026, 6, 30),
        closing_balance=Decimal("2539.65"),
        inserted_count=10,
        duplicate_count=2,
        created_at=datetime(2026, 7, 17, 10, 0),
    )
    defaults.update(kwargs)
    return ImportBatchRead(**defaults)


def _rule_read(**kwargs):
    defaults = dict(
        id=1,
        pattern="PINGO DOCE",
        amount=None,
        mode="auto",
        description="Pingo Doce",
        merchant="Pingo Doce",
        category_id=10,
        transfer_account_id=None,
        position=0,
        created_at=datetime(2026, 7, 17, 10, 0),
    )
    defaults.update(kwargs)
    return ImportRuleRead(**defaults)


@pytest.fixture
def mock_service():
    svc = AsyncMock()
    svc.available_providers = MagicMock(return_value=["activobank"])
    svc.available_grouped_providers = MagicMock(return_value=["revolut"])
    svc.preview.return_value = _preview_response()
    svc.commit.return_value = ImportCommitResponse(
        batch_id=7, inserted=10, skipped_duplicates=2, rules_created=1
    )
    svc.list_batches.return_value = [_batch_read()]
    svc.delete_batch.return_value = True
    svc.list_rules_page.return_value = [_rule_read()]
    svc.create_rule.return_value = _rule_read(id=2)
    svc.update_rule.return_value = _rule_read(pattern="PINGO DOCE UPDATED")
    svc.reorder_rules.return_value = [_rule_read(id=1), _rule_read(id=2)]
    svc.delete_rule.return_value = True
    return svc


@pytest.fixture
def client(mock_service):
    from app.main import app
    from app.dependencies import get_import_service
    app.dependency_overrides[get_import_service] = lambda: mock_service
    yield TestClient(app)
    app.dependency_overrides.clear()


class TestProviders:
    def test_lists_providers(self, client):
        response = client.get("/finance/imports/providers", headers=AUTH)
        assert response.status_code == 200
        assert response.json() == ["activobank"]

    def test_requires_auth(self, client):
        assert client.get("/finance/imports/providers").status_code == 403


class TestPreview:
    def test_preview_upload(self, client, mock_service):
        response = client.post(
            "/finance/imports/preview",
            headers=AUTH,
            data={"account_id": "1", "provider": "activobank"},
            files={"file": ("mov.csv", b"csv-bytes", "text/csv")},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["provider"] == "activobank"
        assert body["rows"][0]["category_name"] == "Groceries"
        kwargs = mock_service.preview.call_args.kwargs
        assert kwargs["account_id"] == 1
        assert kwargs["filename"] == "mov.csv"
        assert kwargs["provider"] == "activobank"

    def test_preview_without_provider_autodetects(self, client, mock_service):
        response = client.post(
            "/finance/imports/preview",
            headers=AUTH,
            data={"account_id": "1"},
            files={"file": ("mov.csv", b"csv-bytes", "text/csv")},
        )
        assert response.status_code == 200
        assert mock_service.preview.call_args.kwargs["provider"] is None

    def test_unparseable_file_returns_422(self, client, mock_service):
        mock_service.preview.return_value = None
        response = client.post(
            "/finance/imports/preview",
            headers=AUTH,
            data={"account_id": "1"},
            files={"file": ("weird.txt", b"???", "text/plain")},
        )
        assert response.status_code == 422


class TestCommit:
    def test_commit(self, client, mock_service):
        payload = {
            "account_id": 1,
            "provider": "activobank",
            "source_file": "mov.csv",
            "currency": "EUR",
            "rows": [
                {
                    "date_posted": "2026-06-01",
                    "bank_description": "COMPRA 8597 PINGO DOCE",
                    "amount": "-23.17",
                    "type": "expense",
                    "deduplication_hash": "abc123",
                    "description": "Pingo Doce",
                    "category_id": 10,
                    "save_rule": True,
                    "rule_pattern": "PINGO DOCE",
                }
            ],
        }
        response = client.post("/finance/imports/commit", headers=AUTH, json=payload)
        assert response.status_code == 201
        body = response.json()
        assert body["batch_id"] == 7
        assert body["inserted"] == 10
        request = mock_service.commit.call_args[0][0]
        assert request.rows[0].save_rule is True

    def test_requires_auth(self, client):
        assert client.post("/finance/imports/commit", json={}).status_code == 403


class TestBatches:
    def test_list_batches(self, client):
        response = client.get("/finance/imports", headers=AUTH)
        assert response.status_code == 200
        assert response.json()[0]["id"] == 7

    def test_delete_batch(self, client):
        assert client.delete("/finance/imports/7", headers=AUTH).status_code == 204

    def test_delete_missing_batch_404(self, client, mock_service):
        mock_service.delete_batch.return_value = False
        assert client.delete("/finance/imports/99", headers=AUTH).status_code == 404

    def test_download_batch_file(self, client, mock_service):
        mock_service.get_batch_file.return_value = (b"csv-bytes", "mov.csv")
        response = client.get("/finance/imports/7/file", headers=AUTH)
        assert response.status_code == 200
        assert response.content == b"csv-bytes"
        assert 'filename="mov.csv"' in response.headers["content-disposition"]

    def test_download_missing_file_404(self, client, mock_service):
        mock_service.get_batch_file.return_value = None
        assert client.get("/finance/imports/7/file", headers=AUTH).status_code == 404


class TestRules:
    def test_list_rules(self, client):
        response = client.get("/finance/imports/rules", headers=AUTH)
        assert response.status_code == 200
        assert response.json()[0]["pattern"] == "PINGO DOCE"

    def test_list_rules_passes_filters_through(self, client, mock_service):
        response = client.get(
            "/finance/imports/rules",
            headers=AUTH,
            params={"pattern": "pingo", "mode": "auto", "category_id": 10, "limit": 5, "offset": 0},
        )
        assert response.status_code == 200
        filters = mock_service.list_rules_page.call_args[0][0]
        assert filters.pattern == "pingo"
        assert filters.mode == "auto"
        assert filters.category_id == 10
        assert filters.limit == 5

    def test_create_rule(self, client):
        payload = {"pattern": "PAYSHOP", "amount": "-10.00", "mode": "suggest"}
        response = client.post("/finance/imports/rules", headers=AUTH, json=payload)
        assert response.status_code == 201
        assert response.json()["id"] == 2

    def test_update_rule(self, client, mock_service):
        response = client.patch(
            "/finance/imports/rules/1", headers=AUTH, json={"pattern": "PINGO DOCE UPDATED"}
        )
        assert response.status_code == 200
        assert response.json()["pattern"] == "PINGO DOCE UPDATED"
        request = mock_service.update_rule.call_args[0][1]
        assert request.pattern == "PINGO DOCE UPDATED"

    def test_create_rule_with_tags_and_conditions(self, client, mock_service):
        payload = {
            "account_id": 3, "date_from": "2026-12-17", "date_to": "2026-12-23",
            "direction": "expense", "tag_names": ["Travel", " travel "],
        }
        response = client.post("/finance/imports/rules", headers=AUTH, json=payload)
        assert response.status_code == 201
        data = mock_service.create_rule.call_args[0][0]
        assert data.pattern is None
        assert data.account_id == 3
        assert data.date_to == date(2026, 12, 23)
        assert data.direction == "expense"
        assert data.tag_names == ["travel"]

    def test_create_rule_without_any_condition_is_422(self, client, mock_service):
        payload = {"pattern": "  ", "direction": "expense", "tag_names": ["work"]}
        response = client.post("/finance/imports/rules", headers=AUTH, json=payload)
        assert response.status_code == 422
        mock_service.create_rule.assert_not_awaited()

    def test_create_rule_with_reversed_dates_is_422(self, client):
        payload = {"account_id": 3, "date_from": "2026-12-23", "date_to": "2026-12-17"}
        assert client.post("/finance/imports/rules", headers=AUTH, json=payload).status_code == 422

    def test_create_rule_with_unknown_direction_is_422(self, client):
        payload = {"pattern": "UBER", "direction": "sideways"}
        assert client.post("/finance/imports/rules", headers=AUTH, json=payload).status_code == 422

    def test_update_rule_invalid_merge_is_422(self, client, mock_service):
        mock_service.update_rule.side_effect = InvalidImportRuleError("A rule needs a pattern")
        response = client.patch("/finance/imports/rules/1", headers=AUTH, json={"pattern": ""})
        assert response.status_code == 422
        assert response.json()["detail"] == "A rule needs a pattern"

    def test_list_rules_filters_by_tag_and_account(self, client, mock_service):
        response = client.get("/finance/imports/rules", headers=AUTH, params={"tag": "travel", "account_id": 3})
        assert response.status_code == 200
        filters = mock_service.list_rules_page.call_args[0][0]
        assert filters.tag == "travel"
        assert filters.account_id == 3

    def test_rule_read_includes_new_fields(self, client, mock_service):
        mock_service.list_rules_page.return_value = [
            _rule_read(pattern=None, account_id=3, direction="income", tag_names=["travel"])
        ]
        body = client.get("/finance/imports/rules", headers=AUTH).json()[0]
        assert body["pattern"] is None
        assert body["account_id"] == 3
        assert body["direction"] == "income"
        assert body["tag_names"] == ["travel"]

    def test_update_missing_rule_404(self, client, mock_service):
        mock_service.update_rule.return_value = None
        response = client.patch("/finance/imports/rules/99", headers=AUTH, json={"pattern": "X"})
        assert response.status_code == 404

    def test_reorder_rules(self, client, mock_service):
        response = client.post(
            "/finance/imports/rules/reorder", headers=AUTH, json={"rule_ids": [2, 1]}
        )
        assert response.status_code == 200
        assert [r["id"] for r in response.json()] == [1, 2]
        assert mock_service.reorder_rules.call_args[0][0] == [2, 1]

    def test_delete_rule(self, client):
        assert client.delete("/finance/imports/rules/1", headers=AUTH).status_code == 204

    def test_delete_missing_rule_404(self, client, mock_service):
        mock_service.delete_rule.return_value = False
        assert client.delete("/finance/imports/rules/9", headers=AUTH).status_code == 404


class TestGroupedProviders:
    def test_lists_grouped_providers(self, client):
        response = client.get("/finance/imports/providers-grouped", headers=AUTH)
        assert response.status_code == 200
        assert response.json() == ["revolut"]

    def test_requires_auth(self, client):
        assert client.get("/finance/imports/providers-grouped").status_code == 403


class TestDetectCurrencies:
    def test_returns_detection(self, client, mock_service):
        mock_service.detect_currencies.return_value = DetectCurrenciesResponse(
            provider="revolut",
            currencies=[
                CurrencyDetection(
                    currency="EUR", row_count=10, auto_account_id=1,
                    candidate_accounts=[CurrencyCandidateAccount(id=1, name="Revolut EUR")],
                ),
                CurrencyDetection(currency="PLN", row_count=5, auto_account_id=None, candidate_accounts=[]),
            ],
        )
        response = client.post(
            "/finance/imports/detect-currencies",
            headers=AUTH,
            data={"provider": "revolut"},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )
        assert response.status_code == 200
        body = response.json()
        assert len(body["currencies"]) == 2
        assert body["currencies"][0]["auto_account_id"] == 1

    def test_unknown_provider_returns_422(self, client, mock_service):
        mock_service.detect_currencies.return_value = None
        response = client.post(
            "/finance/imports/detect-currencies",
            headers=AUTH,
            data={"provider": "nope"},
            files={"file": ("x.csv", b"x", "text/csv")},
        )
        assert response.status_code == 422

    def test_requires_auth(self, client):
        response = client.post(
            "/finance/imports/detect-currencies",
            data={"provider": "revolut"},
            files={"file": ("x.csv", b"x", "text/csv")},
        )
        assert response.status_code == 403


class TestPreviewGrouped:
    def _grouped_response(self):
        return ImportPreviewGroupedResponse(
            provider="revolut",
            source_file="revolut.csv",
            groups=[
                ImportCurrencyGroup(
                    currency="EUR", account_id=1, account_name="Revolut EUR",
                    rows=[_preview_row()], new_count=1, duplicate_count=0, needs_review_count=0,
                )
            ],
            new_count=1, duplicate_count=0, needs_review_count=0,
        )

    def test_preview_grouped(self, client, mock_service):
        mock_service.preview_grouped.return_value = self._grouped_response()
        response = client.post(
            "/finance/imports/preview-grouped",
            headers=AUTH,
            data={"provider": "revolut", "account_map": '{"EUR": 1}'},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["groups"][0]["currency"] == "EUR"
        kwargs = mock_service.preview_grouped.call_args.kwargs
        assert kwargs["account_map"] == {"EUR": 1}

    def test_invalid_account_map_json_returns_400(self, client):
        response = client.post(
            "/finance/imports/preview-grouped",
            headers=AUTH,
            data={"provider": "revolut", "account_map": "not json"},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )
        assert response.status_code == 400

    def test_service_error_returns_400(self, client, mock_service):
        mock_service.preview_grouped.side_effect = InvalidGroupedImportError(
            "No account selected for currency(ies): PLN"
        )
        response = client.post(
            "/finance/imports/preview-grouped",
            headers=AUTH,
            data={"provider": "revolut", "account_map": "{}"},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )
        assert response.status_code == 400
        assert "PLN" in response.json()["detail"]

    def test_unparseable_file_returns_422(self, client, mock_service):
        mock_service.preview_grouped.return_value = None
        response = client.post(
            "/finance/imports/preview-grouped",
            headers=AUTH,
            data={"provider": "revolut", "account_map": "{}"},
            files={"file": ("weird.txt", b"???", "text/plain")},
        )
        assert response.status_code == 422

    def test_requires_auth(self, client):
        response = client.post(
            "/finance/imports/preview-grouped",
            data={"provider": "revolut", "account_map": "{}"},
            files={"file": ("x.csv", b"x", "text/csv")},
        )
        assert response.status_code == 403


class TestCommitGrouped:
    def test_commit_grouped(self, client, mock_service):
        mock_service.commit_grouped.return_value = ImportCommitGroupedResponse(
            batches=[
                ImportCommitBatchResult(
                    batch_id=1, currency="EUR", account_id=1, inserted=5, skipped_duplicates=0
                )
            ],
            total_inserted=5, total_skipped_duplicates=0, rules_created=0,
        )
        payload = {
            "provider": "revolut",
            "account_map": {"EUR": 1},
            "rows": [
                {
                    "date_posted": "2026-06-01",
                    "bank_description": "Bolt",
                    "amount": "-10.00",
                    "type": "expense",
                    "currency": "EUR",
                    "deduplication_hash": "h1",
                }
            ],
        }
        response = client.post("/finance/imports/commit-grouped", headers=AUTH, json=payload)
        assert response.status_code == 201
        assert response.json()["total_inserted"] == 5

    def test_service_error_returns_400(self, client, mock_service):
        mock_service.commit_grouped.side_effect = InvalidGroupedImportError("Account for currency EUR not found")
        payload = {"provider": "revolut", "account_map": {"EUR": 1}, "rows": []}
        response = client.post("/finance/imports/commit-grouped", headers=AUTH, json=payload)
        assert response.status_code == 400

    def test_requires_auth(self, client):
        payload = {"provider": "revolut", "account_map": {}, "rows": []}
        assert client.post("/finance/imports/commit-grouped", json=payload).status_code == 403
