import pytest

from app.config import Settings


class TestCorsOrigins:
    def test_splits_and_trims_the_list(self, monkeypatch):
        monkeypatch.setenv("CORS_ORIGINS", " https://portal.example.com , http://localhost:8080,")

        assert Settings().cors_origin_list == ["https://portal.example.com", "http://localhost:8080"]

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("https://portal.example.com/,http://localhost:8080", "https://portal.example.com"),
            ("https://portal.example.com", "https://portal.example.com"),
            ("", ""),
        ],
    )
    def test_portal_url_is_the_first_origin(self, monkeypatch, raw, expected):
        monkeypatch.setenv("CORS_ORIGINS", raw)

        assert Settings().portal_url == expected
