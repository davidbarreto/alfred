def test_no_script_uses_tailwind_before_it_is_loaded(client, mock_api):
    mock_api["get"].return_value = []

    text = client.get("/tasks/completed").text

    assert "tailwind." not in text.split('src="https://cdn.tailwindcss.com"')[0]
