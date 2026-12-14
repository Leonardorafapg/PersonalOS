"""Bugs found in review; each test reproduces one."""

from datetime import date

from tests.conftest import mcp_call


def _series(client, **extra):
    item = {"title": "Aula", "start": "2026-10-08T19:00", "end": "2026-10-08T20:00", "rrule": "FREQ=WEEKLY;BYDAY=TH",
            **extra}
    env = mcp_call(client, "save_calendar_entries", {"items": [item]}, expect_ok=True)
    return env["data"]["results"][0]["entry"]


def _day(client, d):
    env = mcp_call(client, "get_schedule", {"start_date": d}, expect_ok=True)
    return env["data"]["days"][0]["entries"]


def _move_one(client, series, occurrence, start):
    item = {"id": series["id"], "version": series["version"], "scope": "this", "occurrence_start": occurrence,
            "start": start, "confirm_fixed": True, "reason": "pedido"}
    env = mcp_call(client, "save_calendar_entries", {"items": [item]}, expect_ok=True)
    return env["data"]["results"][0]["entry"]


def test_deleting_a_moved_occurrence_does_not_bring_the_original_back(client):
    s = _series(client)
    moved = _move_one(client, s, "2026-10-15T19:00", "2026-10-15T21:00")
    mcp_call(client, "delete_entity", {"entity_type": "calendar_entry", "id": moved["id"], "confirm_fixed": True,
                                       "reason": "pedido"}, expect_ok=True)
    assert [e for e in _day(client, "2026-10-15") if e["status"] != "cancelled"] == []


def test_moving_the_series_time_does_not_duplicate_a_changed_occurrence(client):
    s = _series(client)
    _move_one(client, s, "2026-10-15T19:00", "2026-10-15T21:00")
    item = {"id": s["id"], "version": s["version"], "start": "2026-10-08T18:00", "confirm_fixed": True,
            "reason": "pedido"}
    mcp_call(client, "save_calendar_entries", {"items": [item]}, expect_ok=True)
    assert [e["start"][11:16] for e in _day(client, "2026-10-15")] == ["21:00"]
    assert [e["start"][11:16] for e in _day(client, "2026-10-22")] == ["18:00"]


def test_series_shift_accepts_mixed_offset_and_local_times(client):
    s = _series(client)
    item = {"id": s["id"], "version": s["version"], "occurrence_start": "2026-10-15T19:00",
            "start": "2026-10-15T18:00-03:00", "end": "2026-10-15T19:30", "confirm_fixed": True, "reason": "pedido"}
    mcp_call(client, "save_calendar_entries", {"items": [item]}, expect_ok=True)
    assert [e["minutes"] for e in _day(client, "2026-10-22")] == [90]


def test_recurring_training_counts_in_the_week(client):
    env = mcp_call(client, "save_routines", {"items": [{"name": "Jiu", "target_per_week": 2}]}, expect_ok=True)
    rid = env["data"]["results"][0]["routine"]["id"]
    _series(client, routine_id=rid)
    routine = mcp_call(client, "get_routines", expect_ok=True)["data"]["routines"][0]
    assert routine["planned_this_week"] == 1


def test_log_study_does_not_mark_a_whole_series_done(client):
    env = mcp_call(client, "save_study_topics", {"items": [{"name": "Python"}]}, expect_ok=True)
    topic = env["data"]["results"][0]["id"]
    s = _series(client)
    mcp_call(client, "log_study", {"topic_id": topic, "minutes": 30, "entry_id": s["id"], "mark_entry_done": True},
             expect_ok=False)


def test_login_rate_limit_survives_a_forged_ip(client):
    from app.core import ratelimit

    codes = []
    for i in range(ratelimit.MAX_ACCOUNT_FAILS + 1 if hasattr(ratelimit, "MAX_ACCOUNT_FAILS") else 31):
        ratelimit._fails.pop("testclient", None)  # a new "IP" on every attempt
        codes.append(client.post("/auth/login", json={"email": "owner@test.dev", "password": "x"}).status_code)
    assert codes[-1] == 429


def test_plan_can_be_saved_again_after_undo(client):
    plan = {"plans": [{"date": "2026-10-09", "summary": "a", "blocks": []}]}
    batch = mcp_call(client, "set_day_plan", plan, expect_ok=True)["meta"]["batch_id"]
    mcp_call(client, "undo_operation", {"batch_id": batch}, expect_ok=True)
    mcp_call(client, "set_day_plan", plan, expect_ok=True)
