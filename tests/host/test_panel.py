"""The agent panel (host/panel.py) without a window, and its texts (host/panel_texts.py)."""

import json
import time
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from nx_mcp.activity import Activity
from nx_mcp.core import catalogue
from nx_mcp.host import panel as panels
from nx_mcp.host import panel_texts


def make_host(**state):
    host = NS(
        running_method=None, current_summary=None, blocked_by=None, waiting_count=0,
        waiting_summary=None, waiting_intent=None, busy_wait=None, card=(), plan=None,
        requested_mode=None, mode="ask", activity=Activity(), _parts_rows=[], dev=False,
        instance=None, stop_requested=False, answer_requested=None, open_log_requested=False,
        change_log_requested=None, grant_toggle_requested=False, show_part_requested=None,
        last_error=None, plan_text=lambda: "plan", _hold_left=lambda: 41.7,
        untested_line=lambda: None, update_line=lambda: None, _notice_line=lambda: None,
        bridge_ready=Mock(), tick=Mock(), show_alert=Mock(),
    )  # fmt: skip
    vars(host).update(state)
    return host


@pytest.fixture
def panel(tmp_path):
    made = panels.ControlPanel.__new__(panels.ControlPanel)
    made.host = make_host(state_dir=tmp_path)
    made.user, made.gdi = Mock(), Mock()
    made.user.IsIconic.return_value = 0
    made.user.DefWindowProcW.return_value = 9
    made.hwnd, made.scale, made.fonts = 3, 1.0, [1, 2]
    made.size, made.scroll = [panels.WIDTH, 92], {"activity": 0, "parts": 0}
    made._class = NS(name="class")
    made.refresh()
    return made


def draw(panel):
    """Lay the panel out (all drawing goes to mocks); its actions."""
    panel._draw(0, panel.size[0], 500)
    return [action for _box, action in panel.zones]


def click(panel, action, **kind):
    draw(panel)
    left, top, right, bottom = next(box for box, found in panel.zones if found == action)
    panel.click((left + right) / 2, (top + bottom) / 2, **kind)


def test_every_command_has_its_own_id():
    ids = [v for k, v in vars(panels).items() if k.startswith("ID_") and isinstance(v, int)]
    assert len(ids) == len(set(ids)) == 11


def test_buttons_and_modes_ask_the_host(panel):
    host = panel.host
    click(panel, panels.ID_CHANGE_LOG)
    assert host.change_log_requested == "" and host.requested_mode is None  # not Auto
    click(panel, panels.ID_AUTO)
    assert host.requested_mode == "auto"
    click(panel, panels.ID_OPEN_LOG)
    assert host.open_log_requested
    assert not {panels.ID_RUN_ONCE, panels.ID_RUN_AUTO, panels.ID_DECLINE} & set(draw(panel))


def test_the_x_stops_and_minimize_does_not(panel):
    click(panel, panels.ID_MINIMIZE)
    panel.user.ShowWindow.assert_called_once_with(3, 6)
    assert not panel.host.stop_requested
    assert panel._message(3, 0x10, 0, 0) == 0 and panel.host.stop_requested
    panel.host.stop_requested = False
    click(panel, panels.ID_STOP)
    assert panel.host.stop_requested


def test_a_request_card_restores_a_minimized_panel_and_minimizes_it_again(panel):
    panel.user.IsIconic.return_value = 1
    panel.host.waiting_count, panel.host.waiting_summary = 1, "Extrude 12 mm"
    panel.update("", "", "ask", "ask")
    panel.user.ShowWindow.assert_called_once_with(3, 4)  # shown, NX keeps the focus
    panel.user.IsIconic.return_value = 0
    for ident, answer in panels.ANSWERS.items():
        click(panel, ident)
        assert panel.host.answer_requested == answer
    assert panels.ID_OPEN_LOG not in draw(panel)
    panel.host.waiting_count = 0
    panel.update("", "", "ask", None)
    assert panel.user.ShowWindow.call_args.args == (3, 7)
    panel.user.ShowWindow.reset_mock()  # an open panel stays as it is
    panel.update("", "", "ask", "ask")
    panel.update("", "", "ask", None)
    panel.user.ShowWindow.assert_not_called()


def test_parts_can_be_selected_shown_and_granted(panel):
    panel.host._parts_rows = [
        {"key": "a", "file": "a.prt", "state": "saved"},
        {"key": "b", "file": "b.prt", "state": "modified"},
    ]
    panel.show_grant({"name": "c", "granted": False})
    assert panel.selected_part() is None
    click(panel, ("part", "b"))
    assert panel.selected_part() == "b"
    click(panel, panels.ID_SHOW_PART)
    assert panel.host.show_part_requested == "b"
    click(panel, ("part", "b"))
    assert panel.selected_part() is None  # a second click unselects
    click(panel, ("part", "a"), double=True)
    assert panel.host.show_part_requested == "a"
    click(panel, panels.ID_GRANT)
    assert panel.host.grant_toggle_requested
    panel.show_grant(None)
    assert panels.ID_GRANT not in draw(panel)


def test_language_and_closed_groups_are_remembered(panel, monkeypatch):
    click(panel, ("lang", "ru"))
    assert panel.title == "Агент NX"
    click(panel, ("group", "mode"))
    assert panels.ID_AUTO not in draw(panel)
    saved = json.loads((panel.host.state_dir / "panel.json").read_text(encoding="utf-8"))
    assert saved["lang"] == "ru" and saved["shut"] == ["mode"]
    again = panels.ControlPanel.__new__(panels.ControlPanel)
    again.host, again.user, again.size = panel.host, panel.user, [1, 1]
    again._load()
    assert again.lang == "ru" and again.shut == {"mode"} and again.size == [panels.WIDTH, 92]


def test_window_messages(panel):
    host = panel.host
    panel._message(3, panels.WM_BRIDGE_ACCEPT, 0, 0)
    panel._message(3, panels.WM_HOST_WAKE, 0, 0)
    panel._message(3, panels.WM_HOST_ALERT, 0, 0)
    for called in (host.bridge_ready, host.tick, host.show_alert):
        called.assert_called_once()
    assert panel._message(3, 999, 0, 0) == 9
    assert panel._message(3, 0x111, None, 0) == 9 and host.last_error
    panel.user.InvalidateRect.reset_mock()
    panel.refresh()  # nothing changed: no repaint
    panel.user.InvalidateRect.assert_not_called()
    panel.close()
    panel.user.DestroyWindow.assert_called_once_with(3)


def test_messages_before_the_window_exists_change_nothing(panel):
    panel.hwnd, panel.title = None, ""
    assert panel._message(3, 0x0005, 0, 0) == 9 and panel.title == ""


def test_texts_are_complete_in_both_languages():
    assert panel_texts.UI["ru"].keys() == panel_texts.UI["en"].keys()
    catalogue.load()
    names = {spec.name for spec in catalogue.specs()}
    assert set(panel_texts.TOOLS) == names


def test_status_follows_the_host():
    def status(lang="ru", **state):
        return panel_texts.view(make_host(**state), lang)["status"]

    assert status() == ("ready", "Готов")
    running = {"running_method": "nx_create_extrude", "current_summary": "Extrude 12 mm"}
    assert status(**running) == ("running", "Выполняется: Вытягивание")
    assert status("en", **running) == ("running", "Running: Extrude 12 mm")
    assert status(**running, plan=(3, 7, "", 0))[1].endswith("3 из 7")
    blocked = status(**running, blocked_by={"title": "Сохранить"})
    assert blocked == ("dialog", "Открыт диалог NX: Сохранить")
    assert status(waiting_count=1)[0] == status(busy_wait=object())[0] == "waiting"


def test_the_card_names_the_exact_step():
    host = make_host(waiting_count=2, waiting_summary="Extrude 12 mm", waiting_intent="ребро",
                     card=(NS(method="nx_create_extrude"),))  # fmt: skip
    assert panel_texts.view(host, "ru")["card"] == [
        "Агент хочет: Вытягивание", "Extrude 12 mm", "«ребро»",
        "Ответьте за 41 с. Ещё в очереди: 1.",
    ]  # fmt: skip


def test_steps_newest_first_with_failures_and_edits():
    host = make_host()
    now = time.time()
    log = host.activity
    log.record("nx_create_sketch", "Create sketch", started=now, duration=0.1,
               result={"data": {"sketch": {"name": "SKETCH_000"}}})  # fmt: skip
    error = NS(details={"mutation_outcome": "rolled_back"}, message="no", code="X")
    log.record("nx_create_hole", "Hole", started=now, duration=0.1, error=error)
    log.engineer_change()
    log.engineer_change()
    rows = [(text, bad) for _clock, text, bad in panel_texts.view(host, "ru")["steps"]]
    assert rows == [("Вы изменили модель, 2 раз", False), ("Отверстие: ошибка, отменено", True),
                    ("Эскиз: SKETCH_000", False)]  # fmt: skip


def test_notices_are_translated_or_shown_as_they_are():
    say = panel_texts.notice
    assert say("You allowed the agent to change cover.", "ru") == (
        "Вы разрешили агенту менять cover."
    )
    assert say("Something new.", "ru") == "Something new."
    assert say("No part is loaded.", "en") == "No part is loaded."
