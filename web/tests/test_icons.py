import pytest

ICONS = ("favicon.ico", "favicon.svg", "apple-touch-icon.png")


@pytest.mark.parametrize("icon", ICONS)
def test_icons_are_public_and_linked_from_login(anon_client, icon):
    assert anon_client.get(f"/static/img/{icon}").status_code == 200
    assert f"/static/img/{icon}" in anon_client.get("/login").text


@pytest.mark.parametrize("icon", ICONS)
def test_icons_are_linked_from_portal_pages(app, icon):
    from app.templates_config import templates

    source, _, _ = templates.env.loader.get_source(templates.env, "base.html")
    assert f"/static/img/{icon}" in source
