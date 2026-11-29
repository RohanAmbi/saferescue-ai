from datetime import date

from saferescue.config import Settings
from saferescue.rag.mission_docs import checklist_for, load_mission_docs, parse_objective, resolve_destination

S = Settings(_env_file=None)
DOCS = load_mission_docs(S.mission_doc_dir)
TODAY = date(2026, 11, 23)


def test_parse_objective_aliases():
    assert parse_objective("Inspect the first-aid station in the earthquake-affected building.", DOCS) == "first_aid_station"
    assert parse_objective("go check the medical station", DOCS) == "first_aid_station"
    assert parse_objective("Inspect Room B", DOCS) == "room_b"
    assert parse_objective("find the cafeteria", DOCS) is None


def test_active_briefing_overrides_site_directory():
    r = resolve_destination("first_aid_station", DOCS, "EX-2026-11", TODAY)
    assert r.status == "resolved" and r.location == "room_b" and r.inspection_point == "ip_first_aid_b"
    assert r.chosen_source.doc_id == "EXB-2026-11"
    assert any("SITE-DIR-001 v3" in o for o in r.overridden)


def test_without_exercise_site_directory_applies_and_superseded_is_ignored():
    r = resolve_destination("first_aid_station", DOCS, None, TODAY)
    assert r.status == "resolved" and r.location == "room_a"
    assert r.chosen_source.version == "3"
    assert "superseded" in r.rationale and "EX-2026-11" in r.rationale


def test_changing_briefing_changes_destination():
    a = resolve_destination("first_aid_station", DOCS, None, TODAY).location
    b = resolve_destination("first_aid_station", DOCS, "EX-2026-11", TODAY).location
    assert a != b


def test_briefing_outside_effective_window_ignored():
    r = resolve_destination("first_aid_station", DOCS, "EX-2026-11", date(2027, 2, 1))
    assert r.location == "room_a"


def test_equal_authority_conflict_requires_clarification():
    r = resolve_destination("first_aid_station", DOCS, "EX-2026-12", TODAY)
    assert r.status == "conflict" and len(r.conflicting_sources) == 2


def test_checklist():
    items, ref = checklist_for("first_aid_station", DOCS)
    assert len(items) == 4 and ref.doc_id == "CHK-FIRST-AID"
