import httpx


def _account(id=1, name="Checking"):
    return {"id": id, "name": name}


def _category(id=10, name="Groceries"):
    return {"id": id, "name": name}


def _tag(id=3, name="travel"):
    return {"id": id, "name": name}


def _batch(id=7):
    return {
        "id": id, "account_id": 1, "provider": "activobank",
        "source_file": "mov.csv", "stored_file": "activobank/abc_mov.csv",
        "period_start": "2026-06-01",
        "period_end": "2026-06-30", "closing_balance": "2539.65",
        "inserted_count": 10, "duplicate_count": 2,
        "created_at": "2026-07-17T10:00:00",
    }


def _preview_row(**kwargs):
    row = {
        "date_posted": "2026-06-01",
        "date_value": "2026-06-01",
        "bank_description": "COMPRA 8597 PINGO DOCE CONTACTLESS",
        "amount": "-23.17",
        "balance_after": "471.09",
        "type": "expense",
        "status": "new",
        "deduplication_hash": "abc123",
        "description": "Pingo Doce",
        "merchant": "Pingo Doce",
        "category_id": 10,
        "category_name": "Groceries",
        "counterpart_account_id": None,
        "suggestion_source": "rule_auto",
        "confidence": None,
        "needs_review": False,
        "review_reasons": [],
    }
    row.update(kwargs)
    return row


def _currencies():
    return [{"code": "EUR", "symbol": "€"}, {"code": "BRL", "symbol": "R$"}]


def _preview(rows=None, currency="EUR"):
    rows = rows if rows is not None else [_preview_row()]
    return {
        "provider": "activobank",
        "account_id": 1,
        "source_file": "mov.csv",
        "stored_file": "activobank/abc_mov.csv",
        "currency": currency,
        "account_number": "456",
        "period_start": "2026-06-01",
        "period_end": "2026-06-30",
        "closing_balance": "2539.65",
        "rows": rows,
        "new_count": sum(1 for r in rows if r["status"] == "new"),
        "duplicate_count": sum(1 for r in rows if r["status"] == "duplicate"),
        "needs_review_count": sum(1 for r in rows if r["needs_review"]),
    }


def _rule(id=1, **kwargs):
    rule = {
        "id": id, "pattern": "PINGO DOCE", "amount": None, "mode": "auto",
        "description": "Pingo Doce", "merchant": "Pingo Doce",
        "category_id": 10, "transfer_account_id": None,
        "created_at": "2026-07-17T10:00:00",
    }
    rule.update(kwargs)
    return rule


class TestImportPage:
    def test_renders_upload_form_batches_and_rules(self, client, mock_api):
        mock_api["get"].side_effect = [
            [_account()],          # accounts (active)
            ["activobank"],        # providers
            ["revolut"],           # grouped providers
            [_batch()],            # batches
            [_account()],          # accounts for batches context
            [_rule()],             # rules
            [_category()],         # categories for rules context
            [_account()],          # accounts for rules context
            [_tag()],              # tags for rules context
        ]

        resp = client.get("/finance/import")

        assert resp.status_code == 200
        assert "Import bank statement" in resp.text
        assert "activobank" in resp.text
        assert "Checking" in resp.text
        assert "Categorization rules" in resp.text
        assert "PINGO DOCE" in resp.text
        assert "Import multi-currency" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/finance/import", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestImportPreview:
    def test_renders_review_table(self, client, mock_api):
        mock_api["post_multipart"].return_value = _preview()
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1", "provider": "activobank"},
            files={"file": ("mov.csv", b"csv-bytes", "text/csv")},
        )

        assert resp.status_code == 200
        assert "PINGO DOCE" in resp.text
        assert "Review import" in resp.text
        assert "1 new" in resp.text
        call = mock_api["post_multipart"].call_args
        assert call.args[0] == "/finance/imports/preview"
        assert call.kwargs["data"]["account_id"] == "1"
        assert call.kwargs["data"]["provider"] == "activobank"

    def test_row_tags_are_prefilled_from_rules(self, client, mock_api):
        mock_api["post_multipart"].return_value = _preview([_preview_row(tag_names=["travel", "work"])])
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1", "provider": "activobank"},
            files={"file": ("mov.csv", b"csv-bytes", "text/csv")},
        )

        assert 'name="tag_names_0" value="travel, work"' in resp.text

    def test_suggested_trip_tags_are_a_ticked_checkbox(self, client, mock_api):
        mock_api["post_multipart"].return_value = _preview([
            _preview_row(trip_tag_names=["2026", "travel", "rome"]),
            _preview_row(trip_tag_names=["2026", "travel"]),
            _preview_row(),
        ])
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1", "provider": "activobank"},
            files={"file": ("mov.csv", b"csv-bytes", "text/csv")},
        )

        html = resp.text
        assert 'name="trip_tag_names_0" value="2026, travel, rome"' in html
        assert 'name="trip_tags_0" class="checkbox checkbox-xs" data-trip-tags checked' in html
        assert 'name="trip_tags_1" class="checkbox checkbox-xs" data-trip-tags checked' in html
        assert 'name="trip_tags_2"' not in html
        assert "Untick all" in html

    def test_no_trip_tag_bar_without_suggestions(self, client, mock_api):
        mock_api["post_multipart"].return_value = _preview([_preview_row()])
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]
        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1", "provider": "activobank"},
            files={"file": ("mov.csv", b"csv-bytes", "text/csv")},
        )
        assert "Untick all" not in resp.text

    def test_renders_brl_symbol_for_non_eur_statement(self, client, mock_api):
        # Regression: the review screen used to hardcode a "€" glyph for every amount
        # regardless of preview.currency, so BRL statements (Nubank, Banco Inter) showed
        # as if they were EUR even though the backend had parsed/returned "BRL" correctly.
        rows = [_preview_row(amount="-23.17")]
        mock_api["post_multipart"].return_value = _preview(rows, currency="BRL")
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1", "provider": "nubank_card"},
            files={"file": ("nubank.csv", b"x", "text/csv")},
        )

        assert "R$-23.17" in resp.text
        assert "€" not in resp.text

    def test_duplicate_rows_marked_skipped(self, client, mock_api):
        rows = [_preview_row(), _preview_row(status="duplicate", deduplication_hash="dup1")]
        mock_api["post_multipart"].return_value = _preview(rows)
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1"},
            files={"file": ("mov.csv", b"x", "text/csv")},
        )

        assert "already imported" in resp.text

    def test_unlinked_duplicate_rendered_as_link_existing_and_preticked(self, client, mock_api):
        rows = [
            _preview_row(
                status="duplicate", deduplication_hash="dup1", duplicate_reason="already_imported",
                existing_transaction_id=77, installment_plan_id=28, installment_juros="0.90",
            )
        ]
        mock_api["post_multipart"].return_value = _preview(rows)
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1"},
            files={"file": ("mov.pdf", b"x", "application/pdf")},
        )

        assert 'name="existing_transaction_id_0" value="77"' in resp.text
        assert 'name="installment_plan_id_0" value="28"' in resp.text
        assert 'name="installment_juros_0" value="0.90"' in resp.text
        assert "will be linked to its installment plan" in resp.text
        assert 'name="include_0" checked' in resp.text
        assert 'name="force_0"' not in resp.text

    def test_near_duplicate_warning_rendered_and_row_stays_ticked(self, client, mock_api):
        rows = [
            _preview_row(near_duplicate={"transaction_id": 7, "date": "2026-11-27", "label": "Decathlon"})
        ]
        mock_api["post_multipart"].return_value = _preview(rows)
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1"},
            files={"file": ("mov.csv", b"x", "text/csv")},
        )

        assert "Possible duplicate of Decathlon on 2026-11-27" in resp.text
        assert 'name="include_0" checked' in resp.text

    def test_repeated_in_file_duplicate_labeled_distinctly(self, client, mock_api):
        rows = [
            _preview_row(),
            _preview_row(
                status="duplicate", duplicate_reason="repeated_in_file", deduplication_hash="dup1"
            ),
        ]
        mock_api["post_multipart"].return_value = _preview(rows)
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1"},
            files={"file": ("mov.csv", b"x", "text/csv")},
        )

        assert "repeated within this file" in resp.text

    def test_transfer_row_shows_destination_account_select(self, client, mock_api):
        rows = [_preview_row(type="transfer", counterpart_account_id=2)]
        mock_api["post_multipart"].return_value = _preview(rows)
        mock_api["get"].side_effect = [
            [_account(1, "Checking"), _account(2, "Savings")],
            [_category()],
            [],
            _currencies(),
        ]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1"},
            files={"file": ("mov.csv", b"x", "text/csv")},
        )

        assert 'name="counterpart_0"' in resp.text
        assert 'id="transfer-account-0"' in resp.text
        # The select is visible (no "hidden" class) since this row is already a transfer.
        assert 'id="transfer-account-0" class="mt-0.5 "' in resp.text
        assert 'value="2" selected' in resp.text
        # The importing account itself must not be offered as its own destination.
        assert '<option value="1"' not in resp.text

    def test_non_transfer_row_hides_destination_account_select(self, client, mock_api):
        rows = [_preview_row(type="expense")]
        mock_api["post_multipart"].return_value = _preview(rows)
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1"},
            files={"file": ("mov.csv", b"x", "text/csv")},
        )

        assert 'id="transfer-account-0" class="mt-0.5 hidden"' in resp.text

    def test_review_reasons_rendered_for_flagged_rows(self, client, mock_api):
        rows = [
            _preview_row(
                needs_review=True,
                review_reasons=["rule_suggested", "redated_installment"],
            )
        ]
        mock_api["post_multipart"].return_value = _preview(rows)
        mock_api["get"].side_effect = [[_account()], [_category()], [], _currencies()]

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1"},
            files={"file": ("mov.csv", b"x", "text/csv")},
        )

        assert "Rule suggestion, please confirm" in resp.text
        assert "Installment date adjusted to this month" in resp.text

    def test_parse_failure_returns_error(self, client, mock_api):
        mock_api["post_multipart"].side_effect = httpx.HTTPError("boom")

        resp = client.post(
            "/finance/import/preview",
            data={"account_id": "1"},
            files={"file": ("weird.txt", b"???", "text/plain")},
        )

        assert resp.status_code == 422
        assert "Could not parse" in resp.text


class TestImportCommit:
    def test_builds_payload_from_form(self, client, mock_api):
        mock_api["post"].return_value = {
            "batch_id": 7, "inserted": 1, "skipped_duplicates": 0, "rules_created": 1
        }

        resp = client.post(
            "/finance/import/commit",
            json={
                "account_id": "1",
                "provider": "activobank",
                "source_file": "mov.csv",
                "currency": "EUR",
                "period_start": "2026-06-01",
                "period_end": "2026-06-30",
                "closing_balance": "2539.65",
                "stored_file": "activobank/abc_mov.csv",
                "row_count": "2",
                # row 0: included, categorized, saves a rule
                "include_0": "on",
                "date_0": "2026-06-01",
                "bank_description_0": "COMPRA 8597 PINGO DOCE",
                "amount_0": "-23.17",
                "type_0": "expense",
                "hash_0": "abc123",
                "description_0": "Pingo Doce",
                "merchant_0": "Pingo Doce",
                "note_0": "",
                "category_0": "10",
                "save_rule_0": "on",
                "rule_pattern_0": "PINGO DOCE",
                "rule_mode_0": "auto",
                # row 1: not included (no include_1 key)
                "date_1": "2026-06-02",
                "bank_description_1": "OTHER",
                "amount_1": "-5.00",
                "type_1": "expense",
                "hash_1": "def456",
            },
        )

        assert resp.status_code == 200
        assert "Imported" in resp.text
        payload = mock_api["post"].call_args.kwargs["json"]
        assert payload["account_id"] == 1
        assert payload["stored_file"] == "activobank/abc_mov.csv"
        assert len(payload["rows"]) == 1
        row = payload["rows"][0]
        assert row["deduplication_hash"] == "abc123"
        assert row["category_id"] == 10
        assert row["save_rule"] is True
        assert row["rule_pattern"] == "PINGO DOCE"
        assert "note" not in row

    def test_builds_installment_plan_actions_and_superseding_row(self, client, mock_api):
        mock_api["post"].return_value = {
            "batch_id": 7, "inserted": 1, "skipped_duplicates": 0, "rules_created": 0
        }

        resp = client.post(
            "/finance/import/commit",
            json={
                "account_id": "1",
                "provider": "activobank_card_pdf",
                "currency": "EUR",
                "row_count": "1",
                "include_0": "on",
                "date_0": "2026-07-03",
                "bank_description_0": "COMPRA 4681 Cars on Booking Amsterdam",
                "amount_0": "-248.46",
                "type_0": "expense",
                "hash_0": "hash-super",
                "supersedes_installment_plan_id_0": "55",
                "plan_action_count": "1",
                "plan_include_0": "on",
                "plan_ref_0": "00024",
                "plan_description_0": "COMPRA 4681 Cars on Booking Amsterdam",
                "plan_total_installments_0": "3",
                "plan_original_amount_0": "248.46",
                "plan_matched_transaction_id_0": "200",
            },
        )

        assert resp.status_code == 200
        payload = mock_api["post"].call_args.kwargs["json"]
        assert payload["rows"][0]["supersedes_installment_plan_id"] == 55
        action = payload["installment_plan_actions"][0]
        assert action == {
            "plan_ref": "00024",
            "description": "COMPRA 4681 Cars on Booking Amsterdam",
            "total_installments": 3,
            "original_amount": "248.46",
            "matched_transaction_id": 200,
        }

    def test_already_tracked_plan_action_not_sent_without_checkbox(self, client, mock_api):
        # already_tracked actions render no checkbox/hidden fields at all (see
        # _finance_import_review.html), so plan_action_count entries missing
        # plan_include_N are simply skipped.
        mock_api["post"].return_value = {
            "batch_id": 7, "inserted": 0, "skipped_duplicates": 0, "rules_created": 0
        }

        resp = client.post(
            "/finance/import/commit",
            json={
                "account_id": "1",
                "provider": "activobank_card_pdf",
                "currency": "EUR",
                "row_count": "0",
                "plan_action_count": "1",
            },
        )

        assert resp.status_code == 200
        payload = mock_api["post"].call_args.kwargs["json"]
        assert payload["installment_plan_actions"] == []

    def test_commit_failure_returns_error(self, client, mock_api):
        mock_api["post"].side_effect = httpx.HTTPError("boom")

        resp = client.post(
            "/finance/import/commit",
            json={"account_id": "1", "provider": "activobank", "row_count": "0"},
        )

        assert resp.status_code == 422

    def test_commit_timeout_does_not_claim_failure(self, client, mock_api):
        # A client-side timeout doesn't mean the backend commit failed -- it may have
        # already succeeded server-side. The message must not say "Import failed."
        mock_api["post"].side_effect = httpx.ReadTimeout("timed out")

        resp = client.post(
            "/finance/import/commit",
            json={"account_id": "1", "provider": "activobank", "row_count": "0"},
        )

        assert resp.status_code == 422
        assert "Import failed." not in resp.text
        assert "may have completed" in resp.text

    def test_forwards_existing_transaction_id_for_link_only_rows(self, client, mock_api):
        mock_api["post"].return_value = {
            "batch_id": 7, "inserted": 0, "skipped_duplicates": 0, "rules_created": 0, "linked_existing": 1
        }

        resp = client.post(
            "/finance/import/commit",
            json={
                "account_id": "1",
                "provider": "activobank_card_pdf",
                "currency": "EUR",
                "row_count": "1",
                "include_0": "on",
                "date_0": "2026-07-03",
                "bank_description_0": "COMPRA 4681 SHOP (00010/2)",
                "amount_0": "-18.21",
                "type_0": "expense",
                "hash_0": "hash-link",
                "existing_transaction_id_0": "77",
                "installment_plan_id_0": "28",
                "installment_juros_0": "0.90",
            },
        )

        assert resp.status_code == 200
        row = mock_api["post"].call_args.kwargs["json"]["rows"][0]
        assert row["existing_transaction_id"] == 77
        assert row["installment_plan_id"] == 28
        assert row["installment_juros"] == "0.90"
        assert "force" not in row

    def test_forwards_batch_and_per_row_tags(self, client, mock_api):
        mock_api["post"].return_value = {
            "batch_id": 7, "inserted": 2, "skipped_duplicates": 0, "rules_created": 0
        }

        client.post(
            "/finance/import/commit",
            json={
                "account_id": "1",
                "provider": "activobank",
                "row_count": "2",
                "tag_names": "Travel",
                "include_0": "on",
                "date_0": "2026-07-03",
                "bank_description_0": "SHOP A",
                "amount_0": "-10.00",
                "type_0": "expense",
                "hash_0": "h0",
                "tag_names_0": "Rome, Dinner",
                "include_1": "on",
                "date_1": "2026-07-04",
                "bank_description_1": "SHOP B",
                "amount_1": "-5.00",
                "type_1": "expense",
                "hash_1": "h1",
                "tag_names_1": "",
            },
        )

        payload = mock_api["post"].call_args.kwargs["json"]
        assert payload["tag_names"] == ["Travel"]
        assert payload["rows"][0]["tag_names"] == ["Rome", "Dinner"]
        assert "tag_names" not in payload["rows"][1]

    def test_forwards_trip_tags_only_for_ticked_rows(self, client, mock_api):
        mock_api["post"].return_value = {"batch_id": 7, "inserted": 2, "skipped_duplicates": 0, "rules_created": 0}
        row = {"date_{i}": "2026-07-03", "bank_description_{i}": "SHOP", "amount_{i}": "-1.00", "type_{i}": "expense",
               "hash_{i}": "h{i}", "include_{i}": "on", "trip_tag_names_{i}": "2026, travel"}
        form = {"account_id": "1", "provider": "activobank", "row_count": "2", "trip_tags_0": "on"}
        for i in (0, 1):
            form.update({k.format(i=i): v.format(i=i) for k, v in row.items()})

        client.post("/finance/import/commit", json=form)

        rows = mock_api["post"].call_args.kwargs["json"]["rows"]
        assert rows[0]["trip_tag_names"] == ["2026", "travel"]
        assert "trip_tag_names" not in rows[1]

    def test_commit_uses_extended_timeout(self, client, mock_api):
        mock_api["post"].return_value = {
            "batch_id": 7, "inserted": 1, "skipped_duplicates": 0, "rules_created": 0
        }

        client.post(
            "/finance/import/commit",
            json={"account_id": "1", "provider": "activobank", "row_count": "0"},
        )

        assert mock_api["post"].call_args.kwargs["timeout"] == 60.0

    def test_surfaces_validation_error_detail(self, client, mock_api):
        # FastAPI's own request-validation failures return `detail` as a list of
        # {loc, msg} objects, not a plain string -- must not collapse to the generic
        # "Import failed." message, or the real cause is invisible to the user.
        request = httpx.Request("POST", "http://backend/finance/imports/commit")
        response = httpx.Response(
            422,
            json={"detail": [{"loc": ["body", "rows", 0, "date_posted"], "msg": "Field required"}]},
            request=request,
        )
        mock_api["post"].side_effect = httpx.HTTPStatusError("Unprocessable", request=request, response=response)

        resp = client.post(
            "/finance/import/commit",
            json={"account_id": "1", "provider": "activobank", "row_count": "0"},
        )

        assert resp.status_code == 422
        assert "rows.0.date_posted" in resp.text
        assert "Field required" in resp.text

    def test_invalid_json_body_returns_error(self, client):
        resp = client.post(
            "/finance/import/commit",
            content=b"not json",
            headers={"Content-Type": "application/json"},
        )

        assert resp.status_code == 422

    def test_large_statement_over_1000_form_fields_still_commits(self, client, mock_api):
        """Regression test: a real statement's row count (~13 fields/row) can exceed
        Starlette's request.form() 1000-field cap. Must not hit that parser at all."""
        mock_api["post"].return_value = {
            "batch_id": 8, "inserted": 120, "skipped_duplicates": 0, "rules_created": 0
        }
        payload = {
            "account_id": "1", "provider": "activobank", "row_count": "120",
        }
        for i in range(120):
            payload[f"include_{i}"] = "on"
            payload[f"date_{i}"] = "2026-06-01"
            payload[f"bank_description_{i}"] = f"ROW {i}"
            payload[f"amount_{i}"] = "-1.00"
            payload[f"type_{i}"] = "expense"
            payload[f"hash_{i}"] = f"hash{i}"

        resp = client.post("/finance/import/commit", json=payload)

        assert resp.status_code == 200
        assert len(mock_api["post"].call_args.kwargs["json"]["rows"]) == 120


class TestImportBatches:
    def test_delete_batch_refreshes_list(self, client, mock_api):
        mock_api["get"].side_effect = [[], [_account()]]

        resp = client.request("DELETE", "/finance/import/batches/7")

        assert resp.status_code == 200
        assert "No imports yet" in resp.text
        mock_api["delete"].assert_awaited_once_with("/finance/imports/7")

    def test_batches_fragment(self, client, mock_api):
        mock_api["get"].side_effect = [[_batch()], [_account()]]

        resp = client.get("/finance/import/batches")

        assert resp.status_code == 200
        assert "activobank" in resp.text
        assert "/finance/import/batches/7/file" in resp.text

    def test_batches_fragment_paginates(self, client, mock_api):
        batches = [_batch(id=i) for i in range(21)]
        mock_api["get"].side_effect = [batches, [_account()]]

        resp = client.get("/finance/import/batches")

        assert resp.status_code == 200
        assert mock_api["get"].call_args_list[0].kwargs["params"] == {"limit": 21, "offset": 0}
        assert resp.text.count("activobank") == 20
        assert "20 imports shown" in resp.text

    def test_download_original_file(self, client, mock_api):
        mock_api["get_bytes"].return_value = (b"csv-bytes", "text/csv")

        resp = client.get("/finance/import/batches/7/file")

        assert resp.status_code == 200
        assert resp.content == b"csv-bytes"
        mock_api["get_bytes"].assert_awaited_once_with("/finance/imports/7/file")

    def test_download_missing_file_404(self, client, mock_api):
        mock_api["get_bytes"].side_effect = httpx.HTTPError("not found")

        resp = client.get("/finance/import/batches/7/file")

        assert resp.status_code == 404


class TestImportRules:
    def test_rules_fragment(self, client, mock_api):
        mock_api["get"].side_effect = [
            [_rule(), _rule(id=2, pattern="PoupeUp", category_id=None, description=None,
                            merchant=None, transfer_account_id=1)],
            [_category()],
            [_account()],
            [_tag()],
        ]

        resp = client.get("/finance/import/rules")

        assert resp.status_code == 200
        assert "PINGO DOCE" in resp.text
        assert "Groceries" in resp.text
        assert "Transfer → Checking" in resp.text

    def test_create_rule_builds_payload(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        resp = client.post(
            "/finance/import/rules",
            data={
                "pattern": " PoupeUp ",
                "mode": "auto",
                "amount": "-10,00",
                "description": "",
                "merchant": "",
                "category_id": "",
                "transfer_account_id": "1",
            },
        )

        assert resp.status_code == 200
        payload = mock_api["post"].call_args.kwargs["json"]
        assert payload["pattern"] == "PoupeUp"
        assert payload["amount"] == "-10.00"
        assert payload["transfer_account_id"] == 1
        assert "category_id" not in payload

    def test_create_rule_failure_reopens_the_form_with_the_reason(self, client, mock_api):
        # htmx only swaps 2xx responses, so a refused rule comes back as the card with the add form open.
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]
        response = httpx.Response(
            422,
            json={"detail": [{"msg": "Value error, A rule needs a pattern, an amount, an account or a date range"}]},
            request=httpx.Request("POST", "http://api/finance/imports/rules"),
        )
        mock_api["post"].side_effect = httpx.HTTPStatusError("422", request=response.request, response=response)

        resp = client.post(
            "/finance/import/rules", data={"pattern": "", "mode": "auto", "direction": "expense", "tag_names": "Work"}
        )

        assert resp.status_code == 200
        assert "A rule needs a pattern, an amount, an account or a date range" in resp.text
        assert '<details class="mb-3" open>' in resp.text
        assert 'value="Work"' in resp.text
        assert '<option value="expense" selected>' in resp.text

    def test_create_rule_with_conditions_and_tags(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        client.post(
            "/finance/import/rules",
            data={
                "pattern": "", "mode": "suggest", "account_id": "1", "date_from": "2026-12-17",
                "date_to": "2026-12-23", "direction": "expense", "tag_names": "Travel, Work",
            },
        )

        payload = mock_api["post"].call_args.kwargs["json"]
        assert payload == {
            "mode": "suggest", "account_id": 1, "date_from": "2026-12-17", "date_to": "2026-12-23",
            "direction": "expense", "tag_names": ["Travel", "Work"],
        }

    def test_rule_row_shows_conditions_tags_and_apply_link(self, client, mock_api):
        rule = _rule(
            pattern=None, account_id=1, date_from="2026-12-17", date_to="2026-12-23", direction="expense",
            amount="-10.00", tag_names=["travel", "work"],
        )
        mock_api["get"].side_effect = [[rule], [_category()], [_account()], [_tag()]]

        resp = client.get("/finance/import/rules")

        assert "any text" in resp.text
        assert "Checking · 2026-12-17 → 2026-12-23 · money out" in resp.text
        assert '<span class="badge badge-sm badge-ghost">work</span>' in resp.text
        assert (
            "/finance/transactions?account_id=1&amp;from_date=2026-12-17&amp;to_date=2026-12-23&amp;type=expense"
            "&amp;min_amount=10.00&amp;max_amount=10.00&amp;bulk_add_tags=travel%2Cwork"
        ) in resp.text

    def test_rule_without_tags_has_no_apply_link(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        resp = client.get("/finance/import/rules")

        assert "bulk_add_tags" not in resp.text

    def test_delete_rule_refreshes_list(self, client, mock_api):
        mock_api["get"].side_effect = [[], [_category()], [_account()], [_tag()]]

        resp = client.request("DELETE", "/finance/import/rules/1")

        assert resp.status_code == 200
        assert "No rules yet" in resp.text
        mock_api["delete"].assert_awaited_once_with("/finance/imports/rules/1")

    def test_card_has_no_reorder_controls(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        resp = client.get("/finance/import/rules")

        assert resp.status_code == 200
        assert "moveRuleLocal(" not in resp.text
        assert "data-rule-id" not in resp.text

    def test_delete_rule_from_full_page_refreshes_full_list(self, client, mock_api):
        mock_api["get"].side_effect = [[], [_category()], [_account()], [_tag()]]

        resp = client.request("DELETE", "/finance/import/rules/1?offset=20&pattern=pingo")

        assert resp.status_code == 200
        assert "No rules match these filters" in resp.text

    def test_card_requests_only_the_latest_five(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        client.get("/finance/import/rules")

        params = mock_api["get"].call_args_list[0].kwargs["params"]
        assert params["limit"] == 5


class TestUpdateRule:
    def test_update_rule_in_card_context(self, client, mock_api):
        mock_api["patch"].return_value = _rule(pattern="PINGO DOCE UPDATED")

        resp = client.request(
            "PATCH",
            "/finance/import/rules/1",
            data={"pattern": "PINGO DOCE UPDATED", "mode": "auto", "category_id": ""},
        )

        assert resp.status_code == 200
        assert "PINGO DOCE UPDATED" in resp.text
        assert 'hx-target="#import-rules"' in resp.text
        payload = mock_api["patch"].call_args.kwargs["json"]
        assert payload["pattern"] == "PINGO DOCE UPDATED"
        assert payload["category_id"] is None

    def test_update_rule_in_full_page_context_targets_full_list(self, client, mock_api):
        mock_api["patch"].return_value = _rule(pattern="PINGO DOCE UPDATED")

        resp = client.request(
            "PATCH",
            "/finance/import/rules/1?offset=20&pattern=pingo",
            data={"pattern": "PINGO DOCE UPDATED", "mode": "auto"},
        )

        assert resp.status_code == 200
        assert 'hx-target="#import-rules-full"' in resp.text
        assert "offset=20" in resp.text

    def test_update_rule_sends_every_field_so_clearing_clears(self, client, mock_api):
        mock_api["patch"].return_value = _rule(tag_names=["work"])

        resp = client.request(
            "PATCH",
            "/finance/import/rules/1",
            data={"pattern": "UBER", "mode": "auto", "account_id": "", "date_from": "", "direction": "income",
                  "tag_names": "work"},
        )

        assert resp.status_code == 200
        payload = mock_api["patch"].call_args.kwargs["json"]
        assert payload["account_id"] is None
        assert payload["date_from"] is None
        assert payload["direction"] == "income"
        assert payload["tag_names"] == ["work"]
        assert "bulk_add_tags=work" in resp.text

    def test_update_rule_refused_shows_the_backend_reason(self, client, mock_api):
        response = httpx.Response(
            422, json={"detail": "date_from must be on or before date_to"},
            request=httpx.Request("PATCH", "http://api/finance/imports/rules/1"),
        )
        mock_api["patch"].side_effect = httpx.HTTPStatusError("422", request=response.request, response=response)

        resp = client.request("PATCH", "/finance/import/rules/1", data={"pattern": "X", "mode": "auto"})

        assert resp.status_code == 422
        assert resp.text == "date_from must be on or before date_to"

    def test_update_rule_failure_returns_422(self, client, mock_api):
        mock_api["patch"].side_effect = httpx.HTTPError("boom")

        resp = client.request("PATCH", "/finance/import/rules/1", data={"pattern": "X", "mode": "auto"})

        assert resp.status_code == 422


class TestImportRulesPage:
    def test_renders_full_rules_page(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        resp = client.get("/finance/import/rules/all")

        assert resp.status_code == 200
        assert "Categorization rules" in resp.text
        assert "PINGO DOCE" in resp.text
        params = mock_api["get"].call_args_list[0].kwargs["params"]
        assert params["limit"] == 21
        assert params["offset"] == 0

    def test_applies_filters_and_pagination_to_list_fragment(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        resp = client.get(
            "/finance/import/rules/all/list",
            params={"pattern": "pingo", "mode": "auto", "category_id": "10", "offset": "20"},
        )

        assert resp.status_code == 200
        params = mock_api["get"].call_args_list[0].kwargs["params"]
        assert params["pattern"] == "pingo"
        assert params["mode"] == "auto"
        assert params["category_id"] == "10"
        assert params["offset"] == 20
        assert params["limit"] == 21

    def test_more_rows_than_page_size_are_truncated(self, client, mock_api):
        rules = [_rule(id=i) for i in range(1, 22)]  # 21 rows from a limit=21 request
        mock_api["get"].side_effect = [rules, [_category()], [_account()], [_tag()]]

        resp = client.get("/finance/import/rules/all/list")

        assert resp.status_code == 200
        assert "20 rules shown" in resp.text

    def test_filters_by_account_and_tag(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        resp = client.get("/finance/import/rules/all", params={"account_id": "1", "tag": "travel"})

        params = mock_api["get"].call_args_list[0].kwargs["params"]
        assert params["account_id"] == "1"
        assert params["tag"] == "travel"
        assert '<option value="travel" selected>' in resp.text
        assert "Clear filters" in resp.text

    def test_requests_precedence_sort(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        client.get("/finance/import/rules/all")

        params = mock_api["get"].call_args_list[0].kwargs["params"]
        assert params["sort"] == "precedence"

    def test_full_page_has_reorder_controls(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule()], [_category()], [_account()], [_tag()]]

        resp = client.get("/finance/import/rules/all/list")

        assert resp.status_code == 200
        assert "moveRuleLocal(1, 'up')" in resp.text
        assert "moveRuleLocal(1, 'down')" in resp.text
        assert 'data-rule-id="1"' in resp.text
        assert 'id="save-rule-order-btn"' in resp.text


class TestReorderRules:
    def test_reorder_forwards_new_order_and_refreshes_full_list(self, client, mock_api):
        mock_api["get"].side_effect = [[_rule(id=2), _rule(id=1)], [_category()], [_account()], [_tag()]]

        resp = client.post(
            "/finance/import/rules/reorder",
            params={"offset": "20"},
            json={"rule_ids": [2, 1]},
        )

        assert resp.status_code == 200
        mock_api["post"].assert_awaited_once_with(
            "/finance/imports/rules/reorder", json={"rule_ids": [2, 1]}
        )
        params = mock_api["get"].call_args_list[0].kwargs["params"]
        assert params["offset"] == 20

    def test_reorder_rejects_invalid_payload(self, client, mock_api):
        resp = client.post("/finance/import/rules/reorder", json={"rule_ids": ["not-an-int"]})

        assert resp.status_code == 422
        mock_api["post"].assert_not_awaited()

    def test_reorder_failure_returns_422(self, client, mock_api):
        mock_api["post"].side_effect = httpx.HTTPError("boom")

        resp = client.post("/finance/import/rules/reorder", json={"rule_ids": [1, 2]})

        assert resp.status_code == 422


def _detection_response(currencies=None):
    return {
        "provider": "revolut",
        "currencies": currencies if currencies is not None else [
            {"currency": "EUR", "row_count": 10, "auto_account_id": 1,
             "candidate_accounts": [{"id": 1, "name": "Revolut EUR"}]},
            {"currency": "PLN", "row_count": 5, "auto_account_id": None, "candidate_accounts": []},
        ],
    }


def _grouped_preview_response():
    return {
        "provider": "revolut",
        "source_file": "revolut.csv",
        "stored_file": "revolut/abc.csv",
        "groups": [
            {
                "currency": "EUR", "account_id": 1, "account_name": "Revolut EUR",
                "period_start": "2026-06-01", "period_end": "2026-06-30", "closing_balance": "100.00",
                "rows": [_preview_row()], "new_count": 1, "duplicate_count": 0, "needs_review_count": 0,
            }
        ],
        "new_count": 1, "duplicate_count": 0, "needs_review_count": 0,
    }


class TestDetectCurrencies:
    def test_renders_currency_map(self, client, mock_api):
        mock_api["post_multipart"].return_value = _detection_response()

        resp = client.post(
            "/finance/import/detect-currencies",
            data={"provider": "revolut"},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )

        assert resp.status_code == 200
        assert "Revolut EUR" in resp.text
        assert "No PLN account exists" in resp.text
        call = mock_api["post_multipart"].call_args
        assert call.args[0] == "/finance/imports/detect-currencies"
        assert call.kwargs["data"]["provider"] == "revolut"

    def test_parse_failure_returns_error(self, client, mock_api):
        mock_api["post_multipart"].side_effect = httpx.HTTPError("boom")

        resp = client.post(
            "/finance/import/detect-currencies",
            data={"provider": "revolut"},
            files={"file": ("weird.txt", b"???", "text/plain")},
        )

        assert resp.status_code == 422
        assert "Could not read" in resp.text


class TestPreviewGrouped:
    def test_renders_grouped_review(self, client, mock_api):
        mock_api["post_multipart"].return_value = _grouped_preview_response()
        mock_api["get"].return_value = [_category()]

        resp = client.post(
            "/finance/import/preview-grouped",
            data={"provider": "revolut", "account_map": '{"EUR": 1}'},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )

        assert resp.status_code == 200
        assert "Revolut EUR" in resp.text
        assert "1 new" in resp.text
        call = mock_api["post_multipart"].call_args
        assert call.args[0] == "/finance/imports/preview-grouped"
        assert call.kwargs["data"]["account_map"] == '{"EUR": 1}'

    def test_surfaces_api_error_detail(self, client, mock_api):
        request = httpx.Request("POST", "http://backend/finance/imports/preview-grouped")
        response = httpx.Response(400, json={"detail": "No account selected for currency(ies): PLN"}, request=request)
        mock_api["post_multipart"].side_effect = httpx.HTTPStatusError(
            "Bad Request", request=request, response=response
        )

        resp = client.post(
            "/finance/import/preview-grouped",
            data={"provider": "revolut", "account_map": "{}"},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )

        assert resp.status_code == 422
        assert "PLN" in resp.text

    def test_generic_error_when_response_not_json(self, client, mock_api):
        request = httpx.Request("POST", "http://backend/finance/imports/preview-grouped")
        response = httpx.Response(400, content=b"not json", request=request)
        mock_api["post_multipart"].side_effect = httpx.HTTPStatusError(
            "Bad Request", request=request, response=response
        )

        resp = client.post(
            "/finance/import/preview-grouped",
            data={"provider": "revolut", "account_map": "{}"},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )

        assert resp.status_code == 422
        assert "Could not preview" in resp.text


class TestCommitGrouped:
    def test_forwards_per_row_tags(self, client, mock_api):
        mock_api["post"].return_value = {
            "batches": [], "total_inserted": 0, "total_skipped_duplicates": 0, "rules_created": 0,
        }

        client.post(
            "/finance/import/commit-grouped",
            json={
                "provider": "revolut",
                "account_map": '{"EUR": 1}',
                "row_count": "1",
                "tag_names": "Travel",
                "include_0": "on",
                "date_0": "2026-06-01",
                "bank_description_0": "Bolt",
                "amount_0": "-20.63",
                "type_0": "expense",
                "currency_0": "EUR",
                "hash_0": "h1",
                "tag_names_0": "Rome",
            },
        )

        payload = mock_api["post"].call_args.kwargs["json"]
        assert payload["tag_names"] == ["Travel"]
        assert payload["rows"][0]["tag_names"] == ["Rome"]

    def test_forwards_ticked_trip_tags(self, client, mock_api):
        mock_api["post"].return_value = {"batches": [], "total_inserted": 0, "total_skipped_duplicates": 0, "rules_created": 0}
        client.post("/finance/import/commit-grouped", json={
            "provider": "revolut", "account_map": '{"EUR": 1}', "row_count": "1", "include_0": "on",
            "date_0": "2026-06-01", "bank_description_0": "Bolt", "amount_0": "-2.00", "type_0": "expense",
            "currency_0": "EUR", "hash_0": "h1", "trip_tags_0": "on", "trip_tag_names_0": "travel, rome",
        })
        assert mock_api["post"].call_args.kwargs["json"]["rows"][0]["trip_tag_names"] == ["travel", "rome"]

    def test_grouped_review_shows_the_trip_tag_checkbox(self, client, mock_api):
        preview = _grouped_preview_response()
        preview["groups"][0]["rows"] = [_preview_row(trip_tag_names=["travel"])]
        mock_api["post_multipart"].return_value = preview
        mock_api["get"].return_value = [_category()]
        resp = client.post(
            "/finance/import/preview-grouped",
            data={"provider": "revolut", "account_map": '{"EUR": 1}'},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )
        assert 'name="trip_tags_0"' in resp.text and "Tick all" in resp.text

    def test_builds_grouped_payload(self, client, mock_api):
        mock_api["post"].return_value = {
            "batches": [{"batch_id": 1, "currency": "EUR", "account_id": 1, "inserted": 1, "skipped_duplicates": 0}],
            "total_inserted": 1, "total_skipped_duplicates": 0, "rules_created": 0,
        }

        resp = client.post(
            "/finance/import/commit-grouped",
            json={
                "provider": "revolut",
                "source_file": "revolut.csv",
                "account_map": '{"EUR": 1, "PLN": 2}',
                "row_count": "2",
                "include_0": "on",
                "date_0": "2026-06-01",
                "bank_description_0": "Bolt",
                "amount_0": "-20.63",
                "type_0": "expense",
                "currency_0": "EUR",
                "hash_0": "h1",
                # row 1 not included (no include_1)
                "date_1": "2026-06-02",
                "bank_description_1": "Other",
                "amount_1": "-5.00",
                "type_1": "expense",
                "currency_1": "PLN",
                "hash_1": "h2",
            },
        )

        assert resp.status_code == 200
        payload = mock_api["post"].call_args.kwargs["json"]
        assert payload["account_map"] == {"EUR": 1, "PLN": 2}
        assert len(payload["rows"]) == 1
        assert payload["rows"][0]["currency"] == "EUR"
        assert payload["rows"][0]["deduplication_hash"] == "h1"

    def test_service_error_surfaces_detail(self, client, mock_api):
        request = httpx.Request("POST", "http://backend/finance/imports/commit-grouped")
        response = httpx.Response(400, json={"detail": "Account for currency EUR not found"}, request=request)
        mock_api["post"].side_effect = httpx.HTTPStatusError(
            "Bad Request", request=request, response=response
        )

        resp = client.post(
            "/finance/import/commit-grouped",
            json={"provider": "revolut", "account_map": "{}", "row_count": "0"},
        )

        assert resp.status_code == 422
        assert "Account for currency EUR not found" in resp.text

    def test_commit_timeout_does_not_claim_failure(self, client, mock_api):
        mock_api["post"].side_effect = httpx.ReadTimeout("timed out")

        resp = client.post(
            "/finance/import/commit-grouped",
            json={"provider": "revolut", "account_map": "{}", "row_count": "0"},
        )

        assert resp.status_code == 422
        assert "Import failed." not in resp.text
        assert "may have completed" in resp.text

    def test_invalid_json_body_returns_error(self, client):
        resp = client.post(
            "/finance/import/commit-grouped",
            content=b"not json",
            headers={"Content-Type": "application/json"},
        )

        assert resp.status_code == 422


class TestGroupedStartedAt:
    def test_review_shows_start_date_time_and_posted_date(self, client, mock_api):
        preview = _grouped_preview_response()
        preview["groups"][0]["rows"] = [_preview_row(date_posted="2026-06-02", started_at="2026-06-01T21:05:09")]
        mock_api["post_multipart"].return_value = preview
        mock_api["get"].return_value = [_category()]

        resp = client.post(
            "/finance/import/preview-grouped",
            data={"provider": "revolut", "account_map": '{"EUR": 1}'},
            files={"file": ("revolut.csv", b"csv-bytes", "text/csv")},
        )

        assert "21:05" in resp.text
        assert "posted 2026-06-02" in resp.text
        assert 'name="started_at_0" value="2026-06-01T21:05:09"' in resp.text

    def test_commit_sends_started_at(self, client, mock_api):
        client.post("/finance/import/commit-grouped", json={
            "provider": "revolut", "account_map": '{"EUR": 1}', "row_count": "1", "include_0": "on",
            "date_0": "2026-06-02", "started_at_0": "2026-06-01T21:05:09", "bank_description_0": "Bolt",
            "amount_0": "-2.00", "type_0": "expense", "currency_0": "EUR", "hash_0": "h1",
        })

        assert mock_api["post"].call_args.kwargs["json"]["rows"][0]["started_at"] == "2026-06-01T21:05:09"


class TestImportAccountWarning:
    def _post(self, client, mock_api, preview):
        mock_api["post_multipart"].return_value = preview
        mock_api["get"].side_effect = [[_account()], [_category()], [_tag()], _currencies()]
        return client.post(
            "/finance/import/preview",
            data={"account_id": "1"},
            files={"file": ("mov.csv", b"data", "text/csv")},
        )

    def test_warns_when_the_account_only_held_other_formats(self, client, mock_api):
        resp = self._post(client, mock_api, {**_preview(), "other_formats": ["coverflex_card"]})

        assert "Check the account." in resp.text
        assert "coverflex_card, but this file is activobank" in resp.text

    def test_no_warning_when_formats_agree(self, client, mock_api):
        resp = self._post(client, mock_api, {**_preview(), "other_formats": []})

        assert "Check the account." not in resp.text
