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


QUESTION = "รถเที่ยวไหนเสี่ยงออกไม่ทันรอบ เพราะอะไร"
MOVES = "ควรย้ายใครไปจุดไหนตอนนี้"


def ask(page: Page, question: str = QUESTION):
    """Asks in the assistant panel: words about moving people get the plan, a summary request the summary."""
    page.fill("#ask-question", question)
    page.click("#ask-go")


def chat(page: Page):
    return page.locator("#ask-result")


def test_a_free_question_is_answered_in_the_chat_and_sends_nothing(page, outbox):
    ask(page)
    expect(chat(page)).to_contain_text("นครราชสีมา", timeout=20_000)
    expect(chat(page)).to_contain_text("367")
    expect(chat(page).get_by_role("status")).to_be_hidden()  # the answer replaced the loading line
    assert outbox.queued() == 0


def test_a_rejected_draft_leaves_the_outbox_empty(page, outbox):
    ask(page, MOVES)
    approval = page.locator("#ask-approval")
    expect(approval).to_be_visible(timeout=20_000)
    assert outbox.queued() == 0  # nothing leaves while it waits for the lead
    approval.get_by_role("button", name="ยกเลิก", exact=True).click()
    expect(chat(page)).to_contain_text("ยกเลิกแล้ว ไม่มีอะไรถูกส่ง")
    expect(approval).to_be_hidden()
    assert outbox.queued() == 0


def test_the_scene_from_question_to_confirmed_move(page, outbox):
    ask(page)
    expect(chat(page)).to_contain_text("นครราชสีมา", timeout=20_000)
    ask(page, MOVES)  # the same session goes on
    approval = page.locator("#ask-approval")
    expect(approval).to_be_visible(timeout=20_000)
    expect(chat(page)).to_contain_text("ย้ายคัดมือ 1 คนไปป้อนสายพาน")
    expect(chat(page).locator("#moves-diagram")).to_be_visible()
    assert outbox.queued() == 0

    approval.get_by_role("button", name="ยืนยัน", exact=True).click()
    expect(chat(page)).to_contain_text("ยืนยันแล้ว เก็บเข้าคิว")
    expect(approval).to_be_hidden()
    assert outbox.queued() == 1
    [(moves,)] = outbox.moves()
    assert [(m["from_role"], m["to_role"], m["people"]) for m in moves] == [("manual_sort", "induct", 1)]

    # asked again: the confirmed move now counts, and there is nothing left to confirm
    ask(page, MOVES)
    expect(chat(page)).to_contain_text("นับการย้ายที่ยืนยันแล้ว: คัดมือ → ป้อนสายพาน 1 คน", timeout=20_000)
    expect(approval).to_be_hidden()
    assert outbox.queued() == 1


def test_the_desk_shows_the_shift_before_anyone_asks(page):
    # the overview query takes about 2 s and more when the machine is busy
    trips = page.locator("#trips")
    expect(trips).to_be_visible(timeout=20_000)
    expect(page.locator("#cards")).to_contain_text("รอคัด")
    expect(page.locator("#flow-chart")).to_be_visible()
    expect(page.get_by_role("img", name="สายคัดแยก")).to_contain_text("เครื่องคัดแยก")
    expect(page.locator("#shift")).to_have_text("กะ 15:00–23:00")
    expect(trips).to_contain_text("ประเมินจากอัตราคัด")  # every leaving truck is weighed against the sort rate
    expect(page.locator("#ask-approval")).to_be_hidden()

    leaving = trips.get_by_role("button", name="รถออก", exact=True)
    arriving = trips.get_by_role("button", name="รถเข้า", exact=True)
    expect(leaving).to_have_attribute("aria-pressed", "true")
    arriving.click()
    expect(arriving).to_have_attribute("aria-pressed", "true")
    expect(trips.get_by_role("heading", name="รถที่กำลังจะเข้า")).to_be_attached()
    expect(trips).not_to_contain_text("ประเมินจากอัตราคัด")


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

    # the chart opens on the last hour, per minute
    plot = page.locator("#flow-chart").get_by_role("img", name=re.compile("^พัสดุต่อนาที"))
    expect(plot).to_have_attribute("aria-label", "พัสดุต่อนาที 15:00 ถึง 16:00", timeout=20_000)
    plot.focus()
    page.keyboard.press("+")
    expect(plot).not_to_have_attribute("aria-label", "พัสดุต่อนาที 15:00 ถึง 16:00")
    plot.dblclick()
    expect(plot).to_have_attribute("aria-label", "พัสดุต่อนาที 15:00 ถึง 16:00")


def test_the_summary_is_asked_for_in_words_and_sends_nothing(page, outbox):
    set_time(page, "2026-12-01T23:00")  # inside every load
    ask(page, "สรุปกะนี้ให้หน่อย")
    expect(chat(page)).to_contain_text("ค้างในศูนย์", timeout=20_000)
    expect(chat(page)).to_contain_text("สรุปกะ 15:00–23:00")
    expect(page.locator("#ask-approval")).to_be_hidden()
    assert outbox.queued() == 0


def test_the_page_speaks_english_and_has_a_dark_mode(page):
    page.get_by_role("button", name="EN").click()
    expect(page.locator("#trips").get_by_role("button", name="Leaving", exact=True)).to_be_visible()
    expect(page.locator("#ask-question")).to_have_attribute("aria-label", re.compile(r"\w"))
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
    expect(chat(narrow)).to_contain_text("นครราชสีมา", timeout=20_000)
    assert narrow.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    narrow.close()


def test_the_menu_is_a_sheet_on_a_narrow_screen(browser, site):
    narrow = browser.new_page(viewport={"width": 390, "height": 800})
    narrow.goto(site)
    expect(narrow.locator("#agent-panel")).to_be_hidden()
    narrow.get_by_role("button", name="เปิดเมนู").click()
    expect(narrow.get_by_role("dialog").get_by_role("button", name="เซสชันใหม่")).to_be_visible()
    narrow.close()


def width(page: Page, selector: str) -> float:
    page.wait_for_timeout(300)  # the panel's width is animated for 150 ms
    return page.locator(selector).bounding_box()["width"]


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
    expect(chat(page)).to_contain_text("นครราชสีมา", timeout=20_000)
    page.keyboard.press("Control+l")
    page.keyboard.press("Control+l")
    expect(chat(page)).to_contain_text("นครราชสีมา")


def test_the_shift_chart_reads_every_line_and_shows_one_against_its_target(page):
    chart = page.locator("#flow-chart")
    lines = chart.locator("path[data-series]")
    expect(lines).to_have_count(3, timeout=20_000)  # per minute: unloaded, onto the belt, sorted
    chart.scroll_into_view_if_needed()
    box = chart.get_by_role("img", name=re.compile("^พัสดุต่อนาที")).bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.6, box["y"] + box["height"] / 2)
    tip = chart.get_by_role("tooltip")
    expect(tip).to_contain_text("ขนลงจากรถ")
    expect(tip).to_contain_text("คัดเสร็จ")
    page.mouse.move(0, 0)
    expect(tip).to_be_hidden()

    sorted_ = chart.get_by_role("button", name="คัดเสร็จ", exact=True)
    sorted_.click()
    expect(sorted_).to_have_attribute("aria-pressed", "true")
    expect(lines).to_have_count(1)
    expect(chart.locator("path[data-goal]")).to_have_count(1)
    expect(chart).to_contain_text(re.compile("ต่ำกว่าเป้า|เกินเป้า|ตรงเป้า"))
    sorted_.click()
    expect(lines).to_have_count(3)
    expect(chart.locator("path[data-goal]")).to_have_count(0)

    chart.get_by_role("button", name="สะสม", exact=True).click()
    expect(chart.get_by_role("img", name=re.compile("^พัสดุสะสม"))).to_be_visible()
