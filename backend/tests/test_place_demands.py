"""What a place demands of visitors: validation, the command flags and the migration's tag mapping."""
import importlib.util
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.assistant.commands.handlers.place import PlaceServices, handle_place
from app.assistant.commands.registry import COMMAND_DEFINITIONS
from app.features.location.places.schemas import PlaceCreate, PlaceRead, PlaceUpdate
from app.features.location.places.service import PlaceService
from place_read_helpers import everyday_read, place_fields

_MIGRATION = Path(__file__).parent.parent / "alembic" / "versions" / "110_place_demands.py"


class TestSchema:
    def test_every_field_is_unknown_by_default(self):
        place = PlaceCreate(name="Tower")
        assert place.model_dump(include={"min_age", "min_height_cm", "step_free", "stroller_ok", "effort", "exposure", "visit_minutes"}) == {
            "min_age": None, "min_height_cm": None, "step_free": None, "stroller_ok": None,
            "effort": None, "exposure": None, "visit_minutes": None,
        }

    def test_values_are_kept_and_enums_are_trimmed_and_lowercased(self):
        place = PlaceCreate(name="Tower", min_age=8, effort=" High ", exposure="Outdoor", step_free=False, visit_minutes=90)
        assert (place.min_age, place.effort, place.exposure, place.step_free, place.visit_minutes) == (8, "high", "outdoor", False, 90)

    @pytest.mark.parametrize("field,value", [
        ("min_age", -1), ("min_age", 121), ("min_height_cm", 10), ("min_height_cm", 300),
        ("visit_minutes", 0), ("visit_minutes", 1441), ("effort", "extreme"), ("exposure", "underwater"),
    ])
    def test_out_of_range_or_unknown_values_are_refused(self, field, value):
        with pytest.raises(ValidationError):
            PlaceCreate(name="Tower", **{field: value})
        with pytest.raises(ValidationError):
            PlaceUpdate(**{field: value})

    def test_update_distinguishes_clearing_from_leaving_alone(self):
        assert PlaceUpdate(min_age=None).model_dump(exclude_unset=True) == {"min_age": None}
        assert PlaceUpdate(notes="x").model_dump(exclude_unset=True) == {"notes": "x"}

    def test_read_carries_the_fields(self):
        read = PlaceRead(**place_fields(min_age=18, exposure="indoor", step_free=True))
        assert (read.min_age, read.exposure, read.step_free, read.effort) == (18, "indoor", True, None)


class TestService:
    async def test_add_stores_the_fields(self):
        service = PlaceService(AsyncMock())
        service._repo = AsyncMock()
        service._repo.get_by_name.return_value = []
        service._repo.city_exists.return_value = True
        await service.add(PlaceCreate(name="Tower", city_id=1, min_age=12, effort="high"))
        fields = service._repo.add.call_args.args[0]
        assert fields["min_age"] == 12 and fields["effort"] == "high" and fields["stroller_ok"] is None


@pytest.fixture
def services():
    s = PlaceServices(
        places=AsyncMock(), everyday=AsyncMock(), travel_times=AsyncMock(), travel=AsyncMock(), visits=AsyncMock(),
        costs=AsyncMock(), cities=AsyncMock(),
    )
    s.everyday.create.return_value = everyday_read(opening_hours=None, today=None)
    s.everyday.update.return_value = everyday_read(opening_hours=None, today=None)
    s.everyday.find.return_value = everyday_read(opening_hours=None, today=None)
    s.everyday.get.return_value = everyday_read(opening_hours=None, today=None, min_age=18)
    s.places.create.return_value = everyday_read(id=5, kind="attraction", opening_hours=None, today=None)
    s.travel.get_place_detail.return_value = None
    s.costs.get_place_costs.return_value = None
    s.travel_times.list_for.return_value = []
    return s


class TestCommand:
    async def test_add_passes_the_fields_to_the_place(self, services):
        await handle_place("add", {
            "name": "Tower", "kind": "attraction", "everyday": "false", "min_age": "8", "min_height_cm": "120",
            "step_free": "no", "stroller_ok": "false", "effort": "High", "exposure": "outdoor", "visit_minutes": "90",
        }, services)

        sent: PlaceCreate = services.places.create.call_args.args[0]
        assert (sent.min_age, sent.min_height_cm, sent.step_free, sent.stroller_ok) == (8, 120, False, False)
        assert (sent.effort, sent.exposure, sent.visit_minutes) == ("high", "outdoor", 90)

    async def test_update_clears_a_field_given_empty(self, services):
        await handle_place("update", {"place": "Tower", "min_age": "", "step_free": ""}, services)

        sent: PlaceUpdate = services.everyday.update.call_args.args[1]
        assert sent.model_dump(exclude_unset=True) == {"min_age": None, "step_free": None}

    async def test_update_leaves_unmentioned_fields_alone(self, services):
        await handle_place("update", {"place": "Tower", "effort": "low"}, services)

        sent: PlaceUpdate = services.everyday.update.call_args.args[1]
        assert sent.model_dump(exclude_unset=True) == {"effort": "low"}

    @pytest.mark.parametrize("arguments", [{"min_age": "adult"}, {"step_free": "maybe"}])
    async def test_a_bad_value_is_a_400(self, services, arguments):
        with pytest.raises(HTTPException) as exc:
            await handle_place("update", {"place": "Tower", **arguments}, services)
        assert exc.value.status_code == 400

    async def test_an_unknown_effort_is_a_400(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_place("update", {"place": "Tower", "effort": "extreme"}, services)
        assert exc.value.status_code == 400

    async def test_show_returns_the_fields(self, services):
        result = await handle_place("show", {"place": "Tower"}, services)
        assert result["min_age"] == 18 and result["effort"] is None

    def test_add_and_update_accept_the_flags(self):
        for command in ("add", "update"):
            flags = COMMAND_DEFINITIONS["place"][command]["flags"]
            assert {flags[f] for f in ("--min-age", "--min-height", "--step-free", "--stroller-ok", "--effort", "--exposure", "--visit-minutes")} == {
                "min_age", "min_height_cm", "step_free", "stroller_ok", "effort", "exposure", "visit_minutes",
            }
        assert "adults only" in COMMAND_DEFINITIONS["place"]["add"]["details"]


class TestMigration:
    @pytest.fixture(scope="class")
    def migration(self):
        spec = importlib.util.spec_from_file_location("migration_110", _MIGRATION)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_chains_after_109(self, migration):
        assert (migration.revision, migration.down_revision) == ("110", "109")

    def test_fill_only_touches_null_columns_and_matches_the_tag(self, migration):
        sql = migration._fill("step_free", "t.name = :tag", "false")
        assert "p.step_free IS NULL" in sql and "t.name = :tag" in sql and sql.startswith("UPDATE location.places p SET step_free = false")

    def test_every_documented_tag_is_mapped(self, migration):
        mapped = {tag: (column, value) for column, tag, value in migration._TAG_FILLS}
        assert mapped["18+"] == ("min_age", "18")
        assert mapped["stairs"] == ("step_free", "false") and mapped["step-free"] == ("step_free", "true")
        assert mapped["no-stroller"] == ("stroller_ok", "false") and mapped["stroller-ok"] == ("stroller_ok", "true")
        assert mapped["long-walk"] == ("effort", "'high'")
        assert {mapped[t][1] for t in ("indoor", "outdoor", "covered")} == {"'indoor'", "'outdoor'", "'covered'"}

    def test_table_and_migration_constraints_agree(self):
        from app.features.location.places.tables import Place
        names = {c.name for c in Place.__table__.constraints}
        assert {"ck_places_min_age", "ck_places_min_height_cm", "ck_places_effort", "ck_places_exposure", "ck_places_visit_minutes"} <= names
        source = _MIGRATION.read_text()
        for name in ("ck_places_min_age", "ck_places_min_height_cm", "ck_places_effort", "ck_places_exposure", "ck_places_visit_minutes"):
            assert name in source
