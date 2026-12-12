from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"


def test_mobile_drawer_is_styled_without_the_tailwind_cdn():
    css = (APP / "static/css/portal.css").read_text()
    phone = css[css.index("@media (max-width: 767px)"):]
    assert "#sidebar {" in phone and "position: fixed" in phone
    assert "translateX(-100%)" in phone and "#sidebar.open" in phone


def test_toggle_script_sets_the_open_class():
    html = (APP / "templates/base.html").read_text()
    assert "sidebar.classList.add('open')" in html
    assert "sidebar.classList.remove('open')" in html
