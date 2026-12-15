"""The 13 Dec 20:40 scene in a real browser, from the question to the confirmed move.

The page, the API, the graph, the outbox and the read-only role are real. Two things are
stood in: the model replies are the recorded ones (never a live call), and the queues,
heads and trucks are the values the loaded 13 Dec data gave at 20:40, so the scene is the
same on CI's light two weeks of data.
"""

import json
import os
import re
import socket
import threading
import time
from datetime import datetime
from pathlib import Path

import psycopg
import pytest
import uvicorn
from langgraph.checkpoint.memory import InMemorySaver
from playwright.sync_api import Page, expect, sync_playwright
from sortdesk_app import api
from sortdesk_app.agent import BANGKOK, build_graph

pytestmark = [pytest.mark.db, pytest.mark.e2e]

SCENE = next(r for r in json.loads((Path(__file__).parent / "recordings.json").read_text("utf-8")) if r["id"] == "t01")
ADMIN_DSN = os.environ.get("SORTDESK_DSN", "postgresql://postgres:postgres@localhost:5432/sortdesk")
EVENING_END = datetime(2026, 12, 13, 22, 59, tzinfo=BANGKOK)  # the last minute of the shift the scene is in


def unavailable(reason: str):
    """A missing database is a skip on a laptop but a failure on CI, where the browser test must run."""
    if os.environ.get("CI"):
        pytest.fail(reason)
    pytest.skip(reason)


def replay(turns):
    left: list = []

    def model(messages):
        if len(messages) == 1:  # a new question starts the recording again
            left[:] = turns
        return left.pop(0)

    return model


@pytest.fixture(scope="module")
def site():
    with pytest.MonkeyPatch.context() as patch:
        trips = [{**t, "cutoff": datetime.fromisoformat(t["cutoff"])} for t in SCENE["trips"]]
        patch.setattr(api.tools, "queues", lambda conn, as_of: SCENE["floor"]["queues"])
        patch.setattr(api.tools, "heads", lambda conn, as_of: SCENE["floor"]["heads"])
        scene_graph = build_graph(
            lambda as_of, hours, limit: trips[:limit],
            api._staffing,
            lambda *args: api._queue(*args),  # looked up per call, so a test can watch it
            InMemorySaver(),
            ("replay", replay(SCENE["turns"])),
        )
        patch.setattr(api, "graph", scene_graph)
        try:
            with api.db.connect() as conn:
                if api.tools.confirmed_moves(conn, EVENING_END):
                    unavailable("the 13 Dec evening shift already has a confirmed move; the scene needs it empty")
        except psycopg.Error as exc:
            unavailable(f"no database with the app schema: {type(exc).__name__}")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                pytest.fail("the app did not start")
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        chromium = p.chromium.launch(args=["--no-sandbox"])  # the container runs as root
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser, site):
    page = browser.new_page()
    page.goto(site)
    page.wait_for_load_state("networkidle")  # the list of queued messages is loaded
    set_time(page, "2026-12-13T20:40")
    yield page
    page.close()


@pytest.fixture
def outbox(site, monkeypatch):
    """Counts what the page queues and removes exactly those rows afterwards (the app's roles cannot delete)."""
    made: list[int] = []
    real_queue = api._queue

    def queue(thread_id, message, effect):
        made.append(real_queue(thread_id, message, effect))
        return made[-1]

    monkeypatch.setattr(api, "_queue", queue)
    try:
        admin = psycopg.connect(ADMIN_DSN, autocommit=True)
    except psycopg.Error as exc:
        unavailable(f"cannot reach the database as the loader: {type(exc).__name__}")

    class Outbox:
        def queued(self):
            return admin.execute("select count(*) from app.outbox where outbox_id = any(%s)", (made,)).fetchone()[0]

        def moves(self):
            rows = admin.execute(
                "select moves from app.outbox where outbox_id = any(%s) and moves is not null", (made,)
            )
            return rows.fetchall()

    yield Outbox()
    admin.execute("delete from app.outbox where outbox_id = any(%s)", (made,))
    admin.close()


def set_time(page: Page, moment: str):
    """Picks the day and types the clock in the time control's popover, as a person would."""
    day, clock = moment.split("T")
    page.get_by_role("button", name="เลือกวันและเวลา").click()
    page.get_by_role("group", name="วัน").get_by_role("button", name=re.compile(rf"^{int(day[8:])} ")).click()
    page.fill("#as_of", clock)
    page.press("#as_of", "Enter")
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name="เลือกวันและเวลา")).to_contain_text(clock)


def open_page(page: Page, name: str):
    page.get_by_role("link", name=name, exact=True).click()


def ask(page: Page):
    page.fill("#ask-question", "รถเที่ยวไหนเสี่ยงออกไม่ทันรอบ เพราะอะไร")
    page.click("#ask-go")
    expect(page.locator("#ask-approval")).to_be_visible()


def suggest_moves(page: Page):
    open_page(page, "ย้ายคน")
    page.click("#plan")
    expect(page.locator("#approval")).to_be_visible()


def press(page: Page, name: str, approval: str = "#approval"):
    page.locator(approval).get_by_role("button", name=name, exact=True).click()


def test_the_question_is_answered_with_numbers_and_their_tables(page, outbox):
    ask(page)
    expect(page.locator("#ask-answer")).to_contain_text("นครราชสีมา")
    expect(page.locator("#ask-answer")).to_contain_text("367")
    expect(page.locator("#ask-numbers")).to_contain_text("kpi.parcel_progress (waiting_sort)")
    expect(page.locator("#ask-source")).to_contain_text("ตอบโดย replay")
    expect(page.locator("#ask-approval")).to_contain_text("[ข้อมูลจำลอง]")
    assert outbox.queued() == 0


@pytest.mark.parametrize(
    "name, button, approval", [("ห้องคุมกะ", "ask-go", "#ask-approval"), ("ย้ายคน", "plan", "#approval")]
)
def test_a_rejected_draft_leaves_the_outbox_empty(page, outbox, name, button, approval):
    open_page(page, name)
    if button == "ask-go":
        page.fill("#ask-question", "รถเที่ยวไหนเสี่ยงออกไม่ทันรอบ เพราะอะไร")
    page.click(f"#{button}")
    expect(page.locator(approval)).to_be_visible()
    assert outbox.queued() == 0  # nothing leaves while it waits for the lead
    press(page, "ยกเลิก", approval)
    expect(page.get_by_text("ยกเลิกแล้ว ไม่มีอะไรถูกส่ง")).to_be_visible()
    expect(page.locator(approval)).to_be_hidden()
    assert outbox.queued() == 0


def test_the_scene_from_question_to_confirmed_move(page, outbox):
    ask(page)
    suggest_moves(page)
    expect(page.locator("#answer")).to_contain_text("ย้ายคัดมือ 1 คนไปป้อนสายพาน")
    expect(page.locator("#cards")).to_contain_text("31,365")
    assert outbox.queued() == 0

    press(page, "ยืนยัน")
    expect(page.get_by_text("ยืนยันแล้ว เก็บเข้าคิว")).to_be_visible()
    expect(page.locator("#outbox")).to_contain_text("ย้ายคัดมือ 1 คนไปป้อนสายพาน")
    assert outbox.queued() == 1
    [(moves,)] = outbox.moves()
    assert [(m["from_role"], m["to_role"], m["people"]) for m in moves] == [("manual_sort", "induct", 1)]

    # the same scene again: the confirmed move now counts, and there is nothing left to confirm
    page.click("#plan")
    expect(page.locator("#answer")).to_contain_text("นับการย้ายที่ยืนยันแล้ว: คัดมือ → ป้อนสายพาน 1 คน")
    expect(page.locator("#cards")).to_contain_text("คนตอนนี้ 5")
    expect(page.locator("#approval")).to_be_hidden()
    assert outbox.queued() == 1


def test_the_desk_shows_the_shift_before_anyone_asks(page):
    # the overview query takes about 2 s and more when the machine is busy
    expect(page.locator("#trips")).to_be_visible(timeout=20_000)
    expect(page.locator("#cards")).to_contain_text("ค้างในศูนย์")
    expect(page.locator("#backlog-chart")).to_be_visible()
    expect(page.locator("#shift")).to_have_text("กะ 15:00–23:00")
    expect(page.locator("#approval")).to_be_hidden()


def test_the_time_control_and_chart_zoom_change_what_is_shown(page):
    expect(page.locator("#trips")).to_be_visible(timeout=20_000)
    trigger = page.get_by_role("button", name="เลือกวันและเวลา")
    page.get_by_role("button", name="ย้อนกลับ 15 นาที").click()
    expect(trigger).to_contain_text("20:25")
    page.get_by_role("slider").fill("0")  # the start of the shift
    expect(trigger).to_contain_text("15:00")
    for _ in range(4):
        page.get_by_role("button", name="เดินหน้า 15 นาที").click()
    expect(trigger).to_contain_text("16:00")

    page.get_by_role("button", name="ซูมออก").click()
    expect(page.get_by_text("12 ชม. ถึง 16:00")).to_be_visible(timeout=20_000)
    page.get_by_role("button", name="เลื่อนไปก่อนหน้า").click()
    expect(page.get_by_text("12 ชม. ถึง 10:00")).to_be_visible()
    page.get_by_role("button", name="กลับค่าเริ่มต้น").click()
    expect(page.get_by_text("ทั้งกะ")).to_be_visible()


def test_the_summary_is_shown_without_a_button_and_sends_nothing(page, outbox):
    set_time(page, "2026-12-01T23:00")  # inside every load
    open_page(page, "สรุปปลายกะ")
    expect(page.locator("#shift")).to_have_text("กะ 15:00–23:00", timeout=20_000)  # the overview takes a while
    expect(page.locator("#cards")).to_contain_text("ค้างในศูนย์")
    expect(page.locator("#result")).to_contain_text("สรุปกะ 15:00–23:00 · ข้อมูลจำลอง")
    expect(page.locator("#source")).to_contain_text("kpi.confirmed_move")
    expect(page.locator("#approval")).to_be_hidden()
    assert outbox.queued() == 0


def test_the_page_speaks_english_and_has_a_dark_mode(page):
    page.get_by_role("button", name="EN").click()
    expect(page.get_by_role("link", name="Shift summary")).to_be_visible()
    expect(page.locator("nav")).to_contain_text("Simulated data")
    page.get_by_role("button", name="Toggle light/dark").click()
    dark = page.evaluate("document.documentElement.classList.contains('dark')")
    page.get_by_role("button", name="Toggle light/dark").click()
    assert dark != page.evaluate("document.documentElement.classList.contains('dark')")


def test_a_narrow_screen_does_not_scroll_sideways(browser, site):
    narrow = browser.new_page(viewport={"width": 390, "height": 800})
    narrow.goto(site)
    narrow.wait_for_load_state("networkidle")
    narrow.get_by_role("button", name="เปิดผู้ช่วย").click()  # the assistant is a sheet on narrow screens
    expect(narrow.get_by_role("dialog")).to_be_visible()
    ask(narrow)
    expect(narrow.locator("#ask-approval")).to_be_visible()
    assert narrow.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    narrow.close()


def test_the_menu_is_a_sheet_on_a_narrow_screen(browser, site):
    narrow = browser.new_page(viewport={"width": 390, "height": 800})
    narrow.goto(site)
    expect(narrow.locator("#sidebar")).to_be_hidden()  # no sidebar beside the page
    expect(narrow.locator("#agent-panel")).to_be_hidden()
    narrow.get_by_role("button", name="เปิดเมนู").click()
    expect(narrow.get_by_role("dialog").get_by_role("link", name="สรุปปลายกะ")).to_be_visible()
    narrow.close()


def width(page: Page, selector: str) -> float:
    page.wait_for_timeout(300)  # the sidebar's width is animated for 150 ms
    return page.locator(selector).bounding_box()["width"]


def test_the_sidebar_folds_to_an_icon_rail_and_the_choice_is_saved(page):
    html = page.locator("html")
    expect(html).to_have_attribute("data-nav", "open")
    assert width(page, "#sidebar") > 200
    page.get_by_role("button", name="ย่อแถบเมนู").click()
    expect(html).to_have_attribute("data-nav", "rail")
    assert width(page, "#sidebar") <= 50
    expect(page.get_by_role("link", name="ย้ายคน")).to_be_visible()  # still reachable as an icon
    page.reload()
    expect(html).to_have_attribute("data-nav", "rail")  # saved
    page.keyboard.press("Control+b")
    expect(html).to_have_attribute("data-nav", "open")
    assert page.evaluate("localStorage.getItem('sortdesk.nav')") == "open"
    page.keyboard.press("Meta+b")
    expect(html).to_have_attribute("data-nav", "rail")


def test_the_agent_panel_folds_and_its_width_is_dragged_and_saved(page):
    html = page.locator("html")
    panel = page.locator("#agent-panel")
    expect(panel).to_be_visible()
    page.get_by_role("button", name="ปิดผู้ช่วย").first.click()
    expect(panel).to_be_hidden()
    expect(html).to_have_attribute("data-chat", "closed")
    page.reload()
    expect(panel).to_be_hidden()  # saved
    page.keyboard.press("Control+l")
    expect(panel).to_be_visible()
    before = width(page, "#agent-panel")
    handle = page.get_by_role("separator", name="ปรับความกว้างของผู้ช่วย").bounding_box()
    x, y = handle["x"] + handle["width"] / 2, handle["y"] + 200
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 120, y, steps=5)
    page.mouse.up()
    wider = width(page, "#agent-panel")
    assert wider == pytest.approx(before + 120, abs=4)
    page.reload()
    expect(panel).to_be_visible()
    assert width(page, "#agent-panel") == pytest.approx(wider, abs=1)  # saved
    assert int(page.evaluate("localStorage.getItem('sortdesk.chat-width')")) == pytest.approx(wider, abs=1)
    page.get_by_role("separator", name="ปรับความกว้างของผู้ช่วย").press("ArrowRight")  # keyboard: narrower
    assert width(page, "#agent-panel") < wider


def test_a_conversation_survives_folding_the_agent_panel(page, outbox):
    ask(page)
    expect(page.locator("#ask-answer")).to_contain_text("นครราชสีมา")
    page.keyboard.press("Control+l")
    page.keyboard.press("Control+l")
    expect(page.locator("#ask-answer")).to_contain_text("นครราชสีมา")


def test_the_charts_mark_now_hide_the_empty_series_and_show_a_hover_tooltip(page):
    chart = page.locator("#backlog-chart")
    expect(chart.locator(".recharts-reference-line")).to_be_visible(timeout=20_000)
    expect(chart).to_contain_text("20:40")  # the dashed "now" line
    expect(page.locator("#flow-chart")).to_contain_text("ยังไม่มีรถออก")  # no flat line at 0 for trucks that have not left
    chart.scroll_into_view_if_needed()
    box = chart.locator(".recharts-surface").bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.6, box["y"] + box["height"] / 2)
    expect(chart.locator(".recharts-tooltip-wrapper")).to_contain_text("เมื่อวาน")
