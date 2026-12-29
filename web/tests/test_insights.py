from datetime import datetime, timedelta, timezone

import httpx


def _memory(id=1, category="fact", content="Likes coffee", importance=0.5, active=True):
    return {
        "id": id, "category": category, "content": content,
        "importance": importance, "active": active, "created_at": "2026-07-01T00:00:00",
    }


def _wm(id=1, key="travel_context", value="Belgium next week", expires_at=None):
    return {
        "id": id, "key": key, "value": value,
        "importance": None, "expires_at": expires_at, "session_id": None,
        "created_at": "2026-07-01T00:00:00",
    }


def _llm_call(id=1, provider="google", model="gemini-2.5-flash", feature="chat",
              tokens_input=100, tokens_output=50, latency_ms=800):
    return {
        "id": id, "provider": provider, "model": model, "feature": feature,
        "tokens_input": tokens_input, "tokens_output": tokens_output, "latency_ms": latency_ms,
        "created_at": "2026-07-01T00:00:00",
    }


def _provider_call(id=1, provider="notion", operation="sync", entity_type="task", status="success"):
    return {
        "id": id, "provider": provider, "operation": operation, "entity_type": entity_type,
        "provider_entity_id": "abc", "status": status, "request_payload": None,
        "response_payload": None, "error": None, "command_execution_id": None,
        "created_at": "2026-07-01T00:00:00",
    }


def _embedding_call(id=1, feature="chat", query_text="find related notes", top_k=5, threshold=0.7,
                     results=None, result_count=0, latency_ms=120):
    return {
        "id": id, "feature": feature, "query_text": query_text, "source_types": None,
        "top_k": top_k, "threshold": threshold, "results": results or [],
        "result_count": result_count, "latency_ms": latency_ms,
        "created_at": "2026-07-01T00:00:00",
    }


def _embedding(id=1, source_type="note", source_id=1, content="Some content", model="text-embedding-3-small"):
    return {
        "id": id, "source_type": source_type, "source_id": source_id, "content": content,
        "model": model, "dimensions": 1536, "embedded_at": "2026-07-01T00:00:00",
    }


def _message(id=1, session_id=1, role="user", content="hello", meta=None):
    return {
        "id": id, "session_id": session_id, "role": role, "content": content,
        "meta": meta, "created_at": "2026-07-01T00:00:00",
    }


def _session(id=1, source="telegram", external_id="chat_1", summary=None, finished_at=None, last_interaction_at=None):
    if last_interaction_at is None:
        last_interaction_at = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    return {
        "id": id, "source": source, "external_id": external_id, "summary": summary,
        "last_interaction_at": last_interaction_at, "created_at": "2026-07-01T00:00:00",
        "finished_at": finished_at,
    }


class TestDeleteMemory:
    def test_deletes_and_returns_empty_body(self, client, mock_api):
        resp = client.delete("/insights/memories/1")

        assert resp.status_code == 200
        assert resp.text == ""
        mock_api["delete"].assert_awaited_once_with("/core/memories/1")
        mock_api["get"].assert_not_awaited()

    def test_returns_422_when_backend_delete_fails(self, client, mock_api):
        request = httpx.Request("DELETE", "http://api/core/memories/1")
        mock_api["delete"].side_effect = httpx.ConnectError("connection refused", request=request)

        resp = client.delete("/insights/memories/1")

        assert resp.status_code == 422


class TestDeleteWorkingMemory:
    def test_deletes_and_returns_empty_body(self, client, mock_api):
        resp = client.delete("/insights/working-memory/1")

        assert resp.status_code == 200
        assert resp.text == ""
        mock_api["delete"].assert_awaited_once_with("/core/working-memory/1")
        mock_api["get"].assert_not_awaited()

    def test_returns_422_when_backend_delete_fails(self, client, mock_api):
        request = httpx.Request("DELETE", "http://api/core/working-memory/1")
        mock_api["delete"].side_effect = httpx.ConnectError("connection refused", request=request)

        resp = client.delete("/insights/working-memory/1")

        assert resp.status_code == 422


class TestInsightsPageWorkingMemoryPreview:
    def test_shows_up_to_five_entries_with_view_all_link(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/core/working-memory":
                return [_wm(id=i, key=f"travel_context_{i}") for i in range(1, 8)]
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "travel_context_5" in resp.text
        assert "travel_context_6" not in resp.text
        assert "travel_context_7" not in resp.text
        assert '/insights/working-memory" class="text-xs text-[#378ADD] hover:underline">View all' in resp.text
        assert "Prev" not in resp.text
        assert "Hide expired" not in resp.text

    def test_fetches_only_active_entries(self, client, mock_api):
        mock_api["get"].return_value = []

        client.get("/insights/")

        wm_call = next(
            c for c in mock_api["get"].call_args_list if c.args and c.args[0] == "/core/working-memory"
        )
        assert wm_call.kwargs["params"]["expired"] == "active"

    def test_resolves_task_reminder_to_readable_label(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/core/working-memory":
                return [_wm(id=1, key="reminder:task:42:2026-07-11", value="reminded")]
            if path == "/organizer/tasks/42":
                return {"id": 42, "title": "Pay rent"}
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "Task: Pay rent" in resp.text
        assert "reminded 2026-07-11" in resp.text

    def test_no_view_all_link_when_empty(self, client, mock_api):
        mock_api["get"].return_value = []

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "No working memory entries." in resp.text


class TestInsightsPageMemoriesPreview:
    def test_shows_up_to_five_entries_with_view_all_link(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/core/memories":
                return [_memory(id=i, content=f"memory {i}") for i in range(1, 8)]
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "memory 5" in resp.text
        assert "memory 6" not in resp.text
        assert "memory 7" not in resp.text
        assert '/insights/memories" class="text-xs text-[#378ADD] hover:underline">View all' in resp.text

    def test_no_view_all_link_when_empty(self, client, mock_api):
        mock_api["get"].return_value = []

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "No memories yet." in resp.text


class TestInsightsPageLlmCharts:
    def test_computes_tokens_spent_per_feature(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/integration/llm-calls":
                return [
                    _llm_call(id=1, feature="chat", tokens_input=100, tokens_output=50),
                    _llm_call(id=2, feature="chat", tokens_input=200, tokens_output=100),
                    _llm_call(id=3, feature="briefing", tokens_input=10, tokens_output=5),
                ]
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "By feature" in resp.text
        assert "Tokens by feature" in resp.text
        assert "450" in resp.text  # chat: 100+50+200+100
        assert "View all" in resp.text

    def test_limits_recent_calls_preview_to_five(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/integration/llm-calls":
                return [_llm_call(id=i, latency_ms=100 + i) for i in range(1, 8)]
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "105 ms" in resp.text
        assert "106 ms" not in resp.text
        assert "107 ms" not in resp.text


class TestLlmCallsPage:
    def test_lists_calls_and_filter_dropdown_options(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/integration/llm-calls/models":
                return ["gemini-2.5-flash", "gpt-4o-mini"]
            if path == "/integration/llm-calls/features":
                return ["briefing", "chat"]
            return [_llm_call(id=1, model="gemini-2.5-flash", feature="chat")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/llm-calls")

        assert resp.status_code == 200
        assert "gemini-2.5-flash" in resp.text
        assert "gpt-4o-mini" in resp.text  # only present via the model filter dropdown
        assert "briefing" in resp.text  # only present via the feature filter dropdown

    def test_applies_filters_as_backend_query_params(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            if path in ("/integration/llm-calls/models", "/integration/llm-calls/features"):
                return []
            seen_params.append(params)
            return [_llm_call(id=1, model="gemini-2.5-flash", feature="chat")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/llm-calls?model=gemini-2.5-flash&feature=chat&q=hello")

        assert resp.status_code == 200
        main_call_params = seen_params[0]
        assert main_call_params["model"] == "gemini-2.5-flash"
        assert main_call_params["feature"] == "chat"
        assert main_call_params["q"] == "hello"
        assert main_call_params["skip"] == 0

    def test_shows_next_link_when_more_than_a_page(self, client, mock_api):
        async def fake_get(path, params=None):
            if path in ("/integration/llm-calls/models", "/integration/llm-calls/features"):
                return []
            return [_llm_call(id=i) for i in range(21)]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/llm-calls")

        assert resp.status_code == 200
        assert "Next →" in resp.text
        assert "offset=20" in resp.text


class TestInsightsPageProviderCallsPreview:
    def test_limits_recent_provider_calls_preview_to_five(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/integration/provider-calls":
                return [_provider_call(id=i, operation=f"op-{i}") for i in range(1, 8)]
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "op-5" in resp.text
        assert "op-6" not in resp.text
        assert "op-7" not in resp.text
        assert '/insights/provider-calls" class="text-xs text-[#378ADD] hover:underline">View all' in resp.text


class TestProviderCallsPage:
    _OPTION_PATHS = {
        "/integration/provider-calls/providers",
        "/integration/provider-calls/operations",
        "/integration/provider-calls/entity-types",
        "/integration/provider-calls/statuses",
    }

    def test_lists_calls_and_filter_dropdown_options(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/integration/provider-calls/providers":
                return ["google_calendar", "notion"]
            if path == "/integration/provider-calls/operations":
                return ["import", "sync"]
            if path in self._OPTION_PATHS:
                return []
            return [_provider_call(id=1, provider="notion", operation="sync", entity_type="task")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/provider-calls")

        assert resp.status_code == 200
        assert "notion" in resp.text
        assert "google_calendar" in resp.text  # only present via the provider filter dropdown
        assert "import" in resp.text  # only present via the operation filter dropdown

    def test_applies_filters_as_backend_query_params(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            if path in self._OPTION_PATHS:
                return []
            seen_params.append(params)
            return [_provider_call(id=1)]

        mock_api["get"].side_effect = fake_get

        resp = client.get(
            "/insights/provider-calls?provider=notion&operation=sync&entity_type=task&status=error&q=oops"
        )

        assert resp.status_code == 200
        main_call_params = seen_params[0]
        assert main_call_params["provider"] == "notion"
        assert main_call_params["operation"] == "sync"
        assert main_call_params["entity_type"] == "task"
        assert main_call_params["status"] == "error"
        assert main_call_params["q"] == "oops"
        assert main_call_params["skip"] == 0

    def test_shows_next_link_when_more_than_a_page(self, client, mock_api):
        async def fake_get(path, params=None):
            if path in self._OPTION_PATHS:
                return []
            return [_provider_call(id=i) for i in range(21)]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/provider-calls")

        assert resp.status_code == 200
        assert "Next →" in resp.text
        assert "offset=20" in resp.text


class TestEmbeddingCallsPage:
    def test_lists_calls_and_filter_dropdown_options(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/integration/embedding-calls/features":
                return ["chat", "finance_category_match"]
            return [_embedding_call(id=1, feature="chat")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/embedding-calls")

        assert resp.status_code == 200
        assert "finance_category_match" in resp.text  # only present via the feature filter dropdown

    def test_applies_filters_as_backend_query_params(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            if path == "/integration/embedding-calls/features":
                return []
            seen_params.append(params)
            return [_embedding_call(id=1, feature="chat")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/embedding-calls?feature=chat&q=hello")

        assert resp.status_code == 200
        main_call_params = seen_params[0]
        assert main_call_params["feature"] == "chat"
        assert main_call_params["q"] == "hello"
        assert main_call_params["skip"] == 0

    def test_shows_next_link_when_more_than_a_page(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/integration/embedding-calls/features":
                return []
            return [_embedding_call(id=i) for i in range(21)]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/embedding-calls")

        assert resp.status_code == 200
        assert "Next →" in resp.text
        assert "offset=20" in resp.text


class TestEmbeddingsPage:
    def test_lists_items_and_filter_dropdown_options(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/core/embeddings/source-types":
                return ["note", "task", "transaction"]
            return [_embedding(id=1, source_type="note")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/embeddings")

        assert resp.status_code == 200
        assert "transaction" in resp.text  # only present via the source type filter dropdown

    def test_applies_filters_as_backend_query_params(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            if path == "/core/embeddings/source-types":
                return []
            seen_params.append(params)
            return [_embedding(id=1, source_type="note")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/embeddings?source_type=note&q=hello")

        assert resp.status_code == 200
        main_call_params = seen_params[0]
        assert main_call_params["source_type"] == "note"
        assert main_call_params["q"] == "hello"
        assert main_call_params["skip"] == 0

    def test_shows_next_link_when_more_than_a_page(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/core/embeddings/source-types":
                return []
            return [_embedding(id=i) for i in range(21)]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/embeddings")

        assert resp.status_code == 200
        assert "Next →" in resp.text
        assert "offset=20" in resp.text


class TestWorkingMemoryPage:
    def test_lists_items_and_filter_dropdown_options(self, client, mock_api):
        async def fake_get(path, params=None):
            if params.get("expired") == "all":
                return [_wm(id=1, key="transient:a"), _wm(id=2, key="language:b")]
            return [_wm(id=1, key="transient:a", value="Fresh fact")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/working-memory")

        assert resp.status_code == 200
        assert "Fresh fact" in resp.text
        assert 'value="transient"' in resp.text  # only present via the type filter dropdown
        assert 'value="language"' in resp.text

    def test_defaults_to_active_expiry_filter(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            seen_params.append(params)
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/working-memory")

        assert resp.status_code == 200
        main_call_params = next(p for p in seen_params if "limit" in p and p["limit"] != 200)
        assert main_call_params["expired"] == "active"

    def test_applies_filters_as_backend_query_params(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            seen_params.append(params)
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/working-memory?key_contains=travel&type=transient&expired=expired")

        assert resp.status_code == 200
        main_call_params = next(p for p in seen_params if p.get("expired") == "expired")
        assert main_call_params["key_contains"] == "travel"
        assert main_call_params["key_prefix"] == "transient"
        assert main_call_params["offset"] == 0

    def test_resolves_reminder_labels(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/core/working-memory":
                return [_wm(id=1, key="reminder:task:42:2026-07-11", value="reminded")]
            if path == "/organizer/tasks/42":
                return {"id": 42, "title": "Pay rent"}
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/working-memory")

        assert resp.status_code == 200
        assert "Task: Pay rent" in resp.text
        assert "reminded 2026-07-11" in resp.text

    def test_shows_the_name_of_a_focus(self, client, mock_api):
        async def fake_get(path, params=None):
            if params.get("expired") == "all":
                return []
            return [_wm(id=1, key="focus:trip", value="Packing first")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/working-memory")

        assert resp.status_code == 200
        assert "Packing first" in resp.text
        assert ">trip</span>" in resp.text

    def test_shows_next_link_when_more_than_a_page(self, client, mock_api):
        async def fake_get(path, params=None):
            if params.get("expired") == "all":
                return []
            return [_wm(id=i, key=f"transient:{i}") for i in range(21)]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/working-memory")

        assert resp.status_code == 200
        assert "Next →" in resp.text
        assert "offset=20" in resp.text


class TestMemoriesPage:
    def test_lists_items_and_filter_dropdown_options(self, client, mock_api):
        async def fake_get(path, params=None):
            if params.get("limit") == 200:
                return [_memory(id=1, category="fact"), _memory(id=2, category="goal")]
            return [_memory(id=1, category="fact", content="Likes coffee")]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/memories")

        assert resp.status_code == 200
        assert "Likes coffee" in resp.text
        assert 'value="fact"' in resp.text
        assert 'value="goal"' in resp.text  # only present via the category filter dropdown

    def test_defaults_to_importance_sort(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            seen_params.append(params)
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/memories")

        assert resp.status_code == 200
        main_call_params = next(p for p in seen_params if p.get("limit") != 200)
        assert main_call_params["sort"] == "importance"

    def test_applies_filters_as_backend_query_params(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            seen_params.append(params)
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/memories?category=fact&q=coffee&sort=created_at")

        assert resp.status_code == 200
        main_call_params = next(p for p in seen_params if p.get("sort") == "created_at")
        assert main_call_params["category"] == "fact"
        assert main_call_params["q"] == "coffee"
        assert main_call_params["offset"] == 0

    def test_shows_next_link_when_more_than_a_page(self, client, mock_api):
        async def fake_get(path, params=None):
            if params.get("limit") == 200:
                return []
            return [_memory(id=i) for i in range(21)]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/memories")

        assert resp.status_code == 200
        assert "Next →" in resp.text
        assert "offset=20" in resp.text


    def test_shows_topics_and_filters_by_one(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            seen_params.append(params)
            return [{**_memory(id=1), "topic": "home"}, _memory(id=2)]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/memories?topic=home")

        assert resp.status_code == 200
        assert '<option value="home" selected>home</option>' in resp.text
        assert 'mr-auto">home</span>' in resp.text
        main_call_params = next(p for p in seen_params if p.get("limit") != 200)
        assert main_call_params["topic"] == "home"


class TestInsightsPageMessagesPreview:
    def test_limits_recent_messages_preview_to_five(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/core/messages":
                return [_message(id=i, content=f"msg {i}") for i in range(1, 8)]
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "msg 5" in resp.text
        assert "msg 6" not in resp.text
        assert "msg 7" not in resp.text
        assert '/insights/messages" class="text-xs text-[#378ADD] hover:underline">View all' in resp.text


class TestInsightsPageSessionsPreview:
    def test_limits_recent_sessions_preview_to_five(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/core/sessions":
                return [_session(id=i, summary=f"session {i}") for i in range(1, 8)]
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert "session 5" in resp.text
        assert "session 6" not in resp.text
        assert "session 7" not in resp.text
        assert '/insights/sessions" class="text-xs text-[#378ADD] hover:underline">View all' in resp.text


class TestMessagesPage:
    def test_lists_messages(self, client, mock_api):
        mock_api["get"].return_value = [_message(id=1, content="hello there")]

        resp = client.get("/insights/messages")

        assert resp.status_code == 200
        assert "hello there" in resp.text

    def test_applies_filters_as_backend_query_params(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            seen_params.append(params)
            return [_message(id=1)]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/messages?role=assistant&source=web&q=hello&session_id=42")

        assert resp.status_code == 200
        params = seen_params[0]
        assert params["role"] == "assistant"
        assert params["source"] == "web"
        assert params["q"] == "hello"
        assert params["session_id"] == "42"
        assert params["skip"] == 0

    def test_shows_next_link_when_more_than_a_page(self, client, mock_api):
        mock_api["get"].return_value = [_message(id=i) for i in range(21)]

        resp = client.get("/insights/messages")

        assert resp.status_code == 200
        assert "Next →" in resp.text
        assert "offset=20" in resp.text


class TestMessageDetail:
    def test_returns_detail_partial(self, client, mock_api):
        mock_api["get"].return_value = _message(id=1, content="the full content")

        resp = client.get("/insights/messages/1/detail")

        assert resp.status_code == 200
        assert "the full content" in resp.text

    def test_returns_422_when_backend_fails(self, client, mock_api):
        request = httpx.Request("GET", "http://api/core/messages/1")
        mock_api["get"].side_effect = httpx.ConnectError("connection refused", request=request)

        resp = client.get("/insights/messages/1/detail")

        assert resp.status_code == 422


class TestSessionsPage:
    def test_lists_sessions(self, client, mock_api):
        mock_api["get"].return_value = [_session(id=1, summary="Morning briefing")]

        resp = client.get("/insights/sessions")

        assert resp.status_code == 200
        assert "Morning briefing" in resp.text

    def test_applies_filters_as_backend_query_params(self, client, mock_api):
        seen_params = []

        async def fake_get(path, params=None):
            seen_params.append(params)
            return [_session(id=1)]

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/sessions?source=telegram&active_only=true&q=briefing")

        assert resp.status_code == 200
        params = seen_params[0]
        assert params["source"] == "telegram"
        assert params["active_only"] is True
        assert params["q"] == "briefing"
        assert params["skip"] == 0

    def test_shows_next_link_when_more_than_a_page(self, client, mock_api):
        mock_api["get"].return_value = [_session(id=i) for i in range(21)]

        resp = client.get("/insights/sessions")

        assert resp.status_code == 200
        assert "Next →" in resp.text
        assert "offset=20" in resp.text


class TestSessionExpiryStatus:
    def test_recent_session_shows_active(self, client, mock_api):
        recent = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        mock_api["get"].return_value = [_session(id=1, last_interaction_at=recent)]

        resp = client.get("/insights/sessions")

        assert resp.status_code == 200
        assert ">active<" in resp.text
        assert ">expired<" not in resp.text

    def test_session_past_expiry_hours_shows_expired(self, client, mock_api):
        old = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
        mock_api["get"].return_value = [_session(id=1, last_interaction_at=old)]

        resp = client.get("/insights/sessions")

        assert resp.status_code == 200
        assert ">expired<" in resp.text
        assert ">active<" not in resp.text

    def test_finished_session_shows_finished_even_if_recent(self, client, mock_api):
        recent = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        mock_api["get"].return_value = [_session(id=1, last_interaction_at=recent, finished_at=recent)]

        resp = client.get("/insights/sessions")

        assert resp.status_code == 200
        assert ">finished<" in resp.text
        assert ">active<" not in resp.text
        assert ">expired<" not in resp.text


class TestSessionDetail:
    def test_returns_detail_partial(self, client, mock_api):
        mock_api["get"].return_value = _session(id=1, summary="Detailed summary")

        resp = client.get("/insights/sessions/1/detail")

        assert resp.status_code == 200
        assert "Detailed summary" in resp.text

    def test_returns_422_when_backend_fails(self, client, mock_api):
        request = httpx.Request("GET", "http://api/core/sessions/1")
        mock_api["get"].side_effect = httpx.ConnectError("connection refused", request=request)

        resp = client.get("/insights/sessions/1/detail")

        assert resp.status_code == 422


def _cmd_execution(id=1, command_name="task.add", source="telegram", status="success"):
    return {
        "id": id, "message_id": None, "source": source, "command_name": command_name,
        "entities": None, "status": status, "result": None, "error": None,
        "entity_type": None, "entity_id": None, "duration_ms": 5, "executed_at": None,
        "created_at": "2026-07-01T00:00:00",
    }


def _api_usage(by_client=None, top_routes=None, days=7):
    by_client = by_client if by_client is not None else []
    return {
        "days": days,
        "total": sum(c["requests"] for c in by_client),
        "by_client": by_client,
        "top_routes": top_routes or [],
    }


def _client_usage(client, requests, errors=0, avg_latency_ms=10.0):
    return {"client": client, "requests": requests, "errors": errors, "avg_latency_ms": avg_latency_ms}


class TestInsightsPageApiUsage:
    def _get_page(self, client, mock_api, summary=None, executions=None):
        async def fake_get(path, params=None):
            if path == "/core/api-requests/summary":
                return summary if summary is not None else _api_usage()
            if path == "/core/command-executions":
                return executions or []
            return []

        mock_api["get"].side_effect = fake_get
        return client.get("/insights/")

    def test_fetches_seven_day_summary(self, client, mock_api):
        self._get_page(client, mock_api)

        call = next(c for c in mock_api["get"].call_args_list if c.args[0] == "/core/api-requests/summary")
        assert call.kwargs["params"] == {"days": 7}

    def test_charts_requests_error_rate_and_latency_per_client(self, client, mock_api):
        summary = _api_usage(by_client=[
            _client_usage("web", requests=8, errors=2, avg_latency_ms=41.6),
            _client_usage("n8n", requests=4, errors=0, avg_latency_ms=12.2),
            _client_usage("unknown", requests=1, errors=1, avg_latency_ms=3.0),
        ])

        resp = self._get_page(client, mock_api, summary=summary)

        assert resp.status_code == 200
        assert 'id="chart-api-clients"' in resp.text
        assert '{"web": 8, "n8n": 4, "unknown": 1}' in resp.text
        assert '{"web": 25.0, "n8n": 0.0, "unknown": 100.0}' in resp.text
        assert '{"web": 42, "n8n": 12, "unknown": 3}' in resp.text

    def test_untagged_callers_get_their_own_bar(self, client, mock_api):
        summary = _api_usage(by_client=[_client_usage("unknown", requests=3)])

        resp = self._get_page(client, mock_api, summary=summary)

        assert '{"unknown": 3}' in resp.text

    def test_top_routes_are_labelled_with_caller_and_method(self, client, mock_api):
        summary = _api_usage(
            by_client=[_client_usage("web", requests=5)],
            top_routes=[{"client": "web", "method": "GET", "route": "/organizer/tasks", "requests": 5, "errors": 0}],
        )

        resp = self._get_page(client, mock_api, summary=summary)

        assert 'id="chart-api-routes"' in resp.text
        assert '{"web GET /organizer/tasks": 5}' in resp.text

    def test_shows_empty_state_when_no_api_requests_recorded(self, client, mock_api):
        resp = self._get_page(client, mock_api)

        assert 'id="chart-api-clients"' not in resp.text
        assert "API &amp; MCP Usage" in resp.text
        assert "No data" in resp.text

    def test_page_still_renders_when_summary_endpoint_fails(self, client, mock_api):
        async def fake_get(path, params=None):
            if path == "/core/api-requests/summary":
                raise httpx.ConnectError("down", request=httpx.Request("GET", "http://api/x"))
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/insights/")

        assert resp.status_code == 200
        assert 'id="chart-api-clients"' not in resp.text


class TestInsightsPageMcpUsage:
    def _get_page(self, client, mock_api, executions):
        async def fake_get(path, params=None):
            if path == "/core/command-executions":
                return executions
            return []

        mock_api["get"].side_effect = fake_get
        return client.get("/insights/")

    def test_charts_commands_by_source(self, client, mock_api):
        executions = [
            _cmd_execution(id=1, source="telegram"),
            _cmd_execution(id=2, source="telegram"),
            _cmd_execution(id=3, source="mcp"),
            _cmd_execution(id=4, source=None),
        ]

        resp = self._get_page(client, mock_api, executions)

        assert 'id="chart-cmd-source"' in resp.text
        assert '{"telegram": 2, "mcp": 1, "unknown": 1}' in resp.text

    def test_mcp_chart_only_counts_mcp_commands(self, client, mock_api):
        executions = [
            _cmd_execution(id=1, command_name="task.add", source="mcp"),
            _cmd_execution(id=2, command_name="task.add", source="mcp"),
            _cmd_execution(id=3, command_name="note.search", source="mcp"),
            _cmd_execution(id=4, command_name="finance.report", source="telegram"),
        ]

        resp = self._get_page(client, mock_api, executions)

        assert 'id="chart-mcp-commands"' in resp.text
        assert '{"task.add": 2, "note.search": 1}' in resp.text

    def test_no_mcp_chart_without_mcp_commands(self, client, mock_api):
        resp = self._get_page(client, mock_api, [_cmd_execution(source="telegram")])

        assert 'id="chart-mcp-commands"' not in resp.text


def _intent_result(text="when is ana's birthday", outcome="shortlist", total=3, expected=None):
    return {
        "text": text, "outcome": outcome, "threshold": 0.7, "shortlist_floor": 0.4, "total_examples": total,
        "matches": [
            {"rank": 1, "similarity": 0.75, "example_id": 1, "phrase": "Show my contacts", "intent": "contact.list"},
            {"rank": 2, "similarity": 0.55, "example_id": 2, "phrase": "Birthday of Rui", "intent": "contact.birthday"},
            {"rank": 3, "similarity": 0.2, "example_id": 3, "phrase": "Weather today", "intent": "weather.current"},
        ],
        "by_intent": [
            {"intent": "contact.list", "best_similarity": 0.75, "best_phrase": "Show my contacts", "best_rank": 1, "examples": 4},
            {"intent": "contact.birthday", "best_similarity": 0.55, "best_phrase": "Birthday of Rui", "best_rank": 2, "examples": 6},
        ],
        "expected": expected,
    }


class TestIntentsPage:
    def test_empty_form_does_not_call_the_backend(self, client, mock_api):
        resp = client.get("/insights/intents")

        assert resp.status_code == 200
        mock_api["post"].assert_not_called()

    def test_posts_one_phrase_per_line_with_limit_and_expect(self, client, mock_api):
        mock_api["post"].return_value = {"results": [_intent_result("a"), _intent_result("b")]}

        resp = client.get("/insights/intents", params={"q": "a\n\n b \n", "expect": "contact.birthday", "show": "3"})

        assert resp.status_code == 200
        path = mock_api["post"].call_args.args[0]
        body = mock_api["post"].call_args.kwargs["json"]
        assert path == "/commands/intent-test"
        assert body == {"texts": ["a", "b"], "limit": 3, "expect": "contact.birthday"}

    def test_renders_scores_threshold_dividers_and_outcome(self, client, mock_api):
        mock_api["post"].return_value = {"results": [_intent_result()]}

        resp = client.get("/insights/intents", params={"q": "x"})

        assert "shortlist" in resp.text
        assert "0.750" in resp.text and "0.550" in resp.text
        assert "Command match from 0.7" in resp.text
        assert "Shortlist from 0.4" in resp.text
        assert "Best example per intent" in resp.text

    def test_shows_expected_rank_and_gap(self, client, mock_api):
        expected = {"intent": "contact.birthday", "best_similarity": 0.55, "best_rank": 2, "gap_to_winner": 0.2}
        mock_api["post"].return_value = {"results": [_intent_result(expected=expected)]}

        resp = client.get("/insights/intents", params={"q": "x", "expect": "contact.birthday"})

        assert "rank 2" in resp.text
        assert "0.200 behind the winner" in resp.text

    def test_shows_masked_text_and_both_scores(self, client, mock_api):
        result = _intent_result()
        result.update(original_top=0.62, masked_text="when is Casey's birthday", masked_top=0.91)
        mock_api["post"].return_value = {"results": [result]}

        resp = client.get("/insights/intents", params={"q": "x"})

        assert "Names masked" in resp.text
        assert "when is Casey&#39;s birthday" in resp.text or "when is Casey's birthday" in resp.text
        assert "Original 0.620 / masked 0.910" in resp.text

    def test_no_masked_line_without_masked_text(self, client, mock_api):
        mock_api["post"].return_value = {"results": [_intent_result()]}

        resp = client.get("/insights/intents", params={"q": "x"})

        assert "Names masked" not in resp.text

    def test_single_phrase_links_to_the_full_ranking(self, client, mock_api):
        mock_api["post"].return_value = {"results": [_intent_result(total=400)]}

        resp = client.get("/insights/intents", params={"q": "x"})

        assert "See all 400" in resp.text
        assert "show=all" in resp.text

    def test_show_all_asks_for_every_row(self, client, mock_api):
        mock_api["post"].return_value = {"results": [_intent_result(total=3)]}

        client.get("/insights/intents", params={"q": "x", "show": "all"})

        assert mock_api["post"].call_args.kwargs["json"]["limit"] >= 400

    def test_batch_has_no_see_all_link(self, client, mock_api):
        mock_api["post"].return_value = {"results": [_intent_result(total=400), _intent_result(total=400)]}

        resp = client.get("/insights/intents", params={"q": "a\nb"})

        assert "See all" not in resp.text
        assert "Test a single phrase" in resp.text

    def test_bad_limit_falls_back_to_default(self, client, mock_api):
        mock_api["post"].return_value = {"results": [_intent_result()]}

        client.get("/insights/intents", params={"q": "x", "show": "abc"})

        assert mock_api["post"].call_args.kwargs["json"]["limit"] == 10

    def test_too_many_phrases_is_refused_without_calling_the_backend(self, client, mock_api):
        resp = client.get("/insights/intents", params={"q": "\n".join(f"p{i}" for i in range(51))})

        assert "At most 50 phrases" in resp.text
        mock_api["post"].assert_not_called()

    def test_backend_400_detail_is_shown(self, client, mock_api):
        request = httpx.Request("POST", "http://api/commands/intent-test")
        response = httpx.Response(400, json={"detail": "Unknown intent 'x'. Valid intents: task.add"}, request=request)
        mock_api["post"].side_effect = httpx.HTTPStatusError("bad", request=request, response=response)

        resp = client.get("/insights/intents", params={"q": "a", "expect": "x"})

        assert resp.status_code == 200
        assert "Unknown intent" in resp.text

    def test_unreachable_backend_is_reported(self, client, mock_api):
        mock_api["post"].side_effect = httpx.ConnectError("down")

        resp = client.get("/insights/intents", params={"q": "a"})

        assert "Could not reach the backend" in resp.text

    def test_entry_points_link_here(self, client, mock_api):
        mock_api["get"].return_value = []
        resp = client.get("/insights/")
        assert "/insights/intents" in resp.text
