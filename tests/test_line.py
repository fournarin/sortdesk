"""The LINE chat: which events get a reply, what the cards hold, and who may call the endpoints."""

import base64
import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from sortdesk_app import api, line, line_menu, line_ui, line_webhook, outbox, question, tools
from sortdesk_app.agent import BANGKOK

AS_OF = datetime(2026, 12, 13, 20, 40, tzinfo=BANGKOK)
LATE: tools.TripRisk = {
    "trip_id": 622,
    "hub_en": "Chiang Mai",
    "hub_th": "เชียงใหม่",
    "cutoff": datetime(2026, 12, 13, 21, 5, tzinfo=BANGKOK),
    "promised": 4738,
    "not_arrived": 0,
    "waiting_sort": 1259,
    "sorted": 3479,
    "on_time": "late",
    "sorted_by": datetime(2026, 12, 13, 22, 19, tzinfo=BANGKOK),
}
STOPPED: tools.TripRisk = {
    **LATE,
    "trip_id": 640,
    "hub_en": "Khon Kaen",
    "hub_th": "ขอนแก่น",
    "on_time": "stopped",
    "sorted_by": None,
}
FINE: tools.TripRisk = {**LATE, "trip_id": 700, "hub_en": "Phuket", "hub_th": "ภูเก็ต", "on_time": "ok"}
BOARD = "https://sortdesk.example"
ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def nothing_said_before(monkeypatch):
    monkeypatch.setattr(api, "_talks", {})
    monkeypatch.setattr(api, "_hubs", lambda: (question.Hub("เชียงใหม่", "Chiang Mai"),))


def nodes(part):
    """Every box, text and picture of a card."""
    if isinstance(part, dict):
        yield part
        for inside in part.get("contents", []) if isinstance(part.get("contents"), list) else part.values():
            yield from nodes(inside)


def links(card):
    return [n["action"]["uri"] for n in nodes(card["contents"]) if n.get("action", {}).get("type") == "uri"]


def text_event(text, source=None, mention=None):
    message = {"type": "text", "id": "1", "text": text}
    if mention:
        message["mention"] = {"mentionees": mention}
    return {
        "type": "message",
        "replyToken": "r",
        "source": source or {"type": "user", "userId": "U1"},
        "message": message,
    }


class Recorder:
    def __init__(self, own_data=False):
        self.asked, self.shown = [], []
        self.own_data = own_data

    def ask(self, question, who):
        self.asked.append((question, who))
        return {
            "question": question,
            "as_of": AS_OF.isoformat(),
            "text": "รถไปเชียงใหม่เสี่ยงที่สุด ตัดรอบ 21:05",
            "numbers": [{"value": "21:05", "source": "kpi.truck.cutoff · รถไปเชียงใหม่"}],
            "draft": None,
        }

    def cards(self, card, lang):
        self.shown.append((card, lang))
        return line.risk_message([LATE], AS_OF, BOARD, lang)

    def reply(self, event):
        return line.messages_for(event, self.ask, self.cards, BOARD, own_data=self.own_data)


GROUP = {"type": "group", "groupId": "C9", "userId": "U1"}


def test_a_question_in_a_one_to_one_chat_gets_a_card_with_its_sources():
    bot = Recorder()
    [card] = bot.reply(text_event("รถไปเชียงใหม่ทันไหมคืนนี้"))
    assert bot.asked == [("รถไปเชียงใหม่ทันไหมคืนนี้", "line:U1")]
    assert card["type"] == "flex" and card["altText"].startswith("รถไปเชียงใหม่")
    body = str(card["contents"]["body"])
    assert "ดูจาก ตารางรถ" in body and "20:40 น." in body
    assert links(card) == [BOARD]
    assert len(card["quickReply"]["items"]) == 4


def test_the_team_talking_in_a_group_gets_no_reply():
    bot = Recorder()
    assert bot.reply(text_event("กินข้าวยัง", GROUP)) == []
    assert bot.asked == []


def test_a_tag_in_a_group_is_cut_out_of_the_question():
    bot = Recorder()
    tag = [{"index": 0, "length": 9, "userId": "Ubot", "isSelf": True}]
    bot.reply(text_event("@sortdesk รถไปเชียงใหม่ทันไหมคืนนี้", GROUP, tag))
    assert bot.asked == [("รถไปเชียงใหม่ทันไหมคืนนี้", "line:U1")]


def test_a_tag_of_someone_else_is_not_a_question_for_the_bot():
    bot = Recorder()
    other = [{"index": 0, "length": 4, "userId": "U2"}]
    assert bot.reply(text_event("@Pim รถไปเชียงใหม่ทันไหมคืนนี้", GROUP, other)) == []


def test_a_slash_in_a_group_reaches_the_bot():
    bot = Recorder()
    bot.reply(text_event("/รถไปเชียงใหม่ทันไหมคืนนี้", GROUP))
    assert bot.asked == [("รถไปเชียงใหม่ทันไหมคืนนี้", "line:U1")]


@pytest.mark.parametrize(
    ("text", "source", "expect"),
    [
        ("ไอดี", {"type": "user", "userId": "U1"}, "U1"),
        ("/id", GROUP, "C9"),
        ("/ID", {"type": "room", "roomId": "R3", "userId": "U1"}, "R3"),
    ],
)
def test_id_tells_where_alerts_for_this_chat_go(text, source, expect):
    [reply] = Recorder().reply(text_event(text, source))
    assert expect in reply["text"]


def test_help_answers_in_the_language_asked():
    [th] = Recorder().reply(text_event("วิธีใช้"))
    [en] = Recorder().reply(text_event("help"))
    assert "ข้อมูลจำลอง" in th["text"] and "simulated data" in en["text"]


def test_help_and_the_group_greeting_do_not_call_a_hubs_own_data_simulated():
    own = Recorder(own_data=True)
    [th] = own.reply(text_event("วิธีใช้"))
    [en] = own.reply(text_event("help"))
    assert "ข้อมูลจำลอง" not in th["text"] and th["text"].endswith("สรุปกะ")
    assert "simulated data" not in en["text"] and en["text"].endswith("shift so far.")
    [hello] = own.reply({"type": "join", "replyToken": "r", "source": GROUP})
    assert "ข้อมูลจำลอง" not in hello["text"] and hello["text"].endswith("/ช่วย เพื่อดูวิธีใช้")
    simulated = Recorder()
    assert simulated.reply(text_event("วิธีใช้"))[0]["text"] == line.WORDS["th"]["help"]
    assert simulated.reply(text_event("help"))[0]["text"] == line.WORDS["en"]["help"]
    assert simulated.reply({"type": "join", "replyToken": "r", "source": GROUP})[0]["text"] == (
        line.WORDS["th"]["hello_group"]
    )


@pytest.mark.parametrize("lang", ["th", "en"])
def test_every_button_opens_its_own_card_without_asking_the_model(lang):
    bot = Recorder()
    for ask in line.ASKS[lang].values():
        bot.reply(text_event(ask))
    assert bot.shown == [(card, lang) for card in line.ASKS[lang]] and bot.asked == []


def test_a_card_answers_however_it_is_asked_and_a_question_about_one_truck_is_a_question():
    bot = Recorder()
    bot.reply(text_event("ตอนนี้เป็นยังไงบ้าง?"))
    bot.reply(text_event("แจ้งเตือน"))
    for text in ("รถคันไหนเสี่ยงบ้างคืนนี้", "ไม่ทัน", "ควรย้ายใครไปขนลง", "สรุปให้หน่อย", "คิวเป็นไงบ้าง"):
        bot.reply(text_event(text))
    assert [card for card, _ in bot.shown] == ["risk"] * 4 + ["moves", "shift", "queue"] and bot.asked == []
    asked = ["ชลบุรีทันไหม", "สรุปเมื่อวาน", "ทำไมรถถึงช้า", "คนป้อนมีกี่คน", "ทำอะไรก่อนดี", "เลื่อนรถชลบุรี 20 นาที"]
    for text in asked:
        bot.reply(text_event(text))
    assert [text for text, _ in bot.asked] == asked and len(bot.shown) == 7


def test_a_greeting_and_a_thank_you_are_answered_without_the_model():
    bot = Recorder()
    assert bot.reply(text_event("สวัสดีครับ"))[0]["text"] == line.WORDS["th"]["help"]
    assert bot.reply(text_event("ขอบคุณครับ"))[0]["text"] == line.WORDS["th"]["thanks"]
    assert bot.reply(text_event("👍"))[0]["text"] == line.WORDS["th"]["noted"]
    assert bot.reply(text_event("bye"))[0]["text"] == line.WORDS["en"]["bye"]
    assert bot.asked == bot.shown == []


def test_a_sticker_gets_a_note_in_a_chat_and_nothing_in_a_group():
    sticker = {**text_event("x"), "message": {"type": "sticker", "id": "2"}}
    assert Recorder().reply(sticker)[0]["text"] == line.WORDS["th"]["only_text"]
    assert Recorder().reply({**sticker, "source": GROUP}) == []


def test_line_greets_a_new_friend_itself_and_the_bot_greets_a_new_group():
    assert Recorder().reply({"type": "follow", "replyToken": "r", "source": {}}) == []
    assert "sortdesk" in Recorder().reply({"type": "join", "replyToken": "r", "source": GROUP})[0]["text"]


def test_events_without_a_reply_token_are_ignored():
    assert Recorder().reply({"type": "unfollow", "source": {"type": "user", "userId": "U1"}}) == []
    assert Recorder().reply({**text_event("hi"), "replyToken": None}) == []


def test_only_late_and_stopped_trucks_are_pushed():
    assert line.at_risk([LATE, FINE, STOPPED]) == [LATE, STOPPED]


def test_how_many_trucks_there_are_is_not_answered_with_those_at_risk():
    read = line.question.read
    assert line.card_of(read("วันนี้มีรถกี่คัน"), "วันนี้มีรถกี่คัน") is None
    assert line.card_of(read("รถกี่คันจะไม่ทัน"), "รถกี่คันจะไม่ทัน") == "risk"


def test_one_alert_card_lists_every_truck():
    card = line.alert_message([LATE, STOPPED], AS_OF, BOARD)
    body = str(card["contents"]["body"])
    assert "เชียงใหม่" in body and "21:05" in body and "เสร็จราว 22:19" in body and "ช้า 1 ชม. 14 นาที" in body
    assert "เหลือคัด 1,259 จาก 4,738 ชิ้น" in body and "รอเครื่องคัดแยก" in body
    assert card["altText"] == "รถ 2 คันมีของไม่ทันรอบ: เชียงใหม่ 21:05, ขอนแก่น 21:05"
    en = line.alert_message([LATE], AS_OF, None, "en")
    assert "Chiang Mai" in str(en["contents"]["body"]) and "uri" not in str(en["contents"])


def test_a_stopped_sorter_is_said_first_and_nothing_is_promised_meanwhile():
    down = {**FLOOR, "stopped_since": AS_OF - timedelta(minutes=39)}
    for lang, since in (("th", "เครื่องคัดแยกหยุดอยู่ตั้งแต่ 20:01 (39 นาที)"), ("en", "sorter has been stopped since 20:01")):
        moves = str(line.moves_message(PLAN, down, AS_OF, BOARD, lang))
        queue = str(line.queue_message(down, WAITS, PLAN, AS_OF, BOARD, lang))
        assert since in moves and since in queue
        assert "2,270" not in moves and "1,629" not in moves and "641" not in moves
    risk = line.risk_message([STOPPED, STOPPED], AS_OF, BOARD)
    assert "ไม่ทันรอบ" not in risk["altText"] and "ของไม่ทันรอบ" not in str(risk["contents"])


def test_an_answer_says_what_it_was_read_from_in_plain_words():
    read = [
        {"value": "21:05", "source": "kpi.truck.cutoff · รถไปเชียงใหม่"},
        {"value": "4", "source": "kpi.staff_on_shift, kpi.planned_staff (สาเหตุ short_staffed)"},
        {"value": "6", "source": "kpi.staff_on_shift"},
    ]
    card = str(line.answer_message({**Recorder().ask("ถาม", "w"), "numbers": read}, BOARD))
    assert "ดูจาก ตารางรถ, คนที่เข้ากะ, แผนกำลังคน" in card and "kpi." not in card


def test_with_no_truck_at_risk_the_card_says_so_and_which_leave_next():
    tight = {**FINE, "trip_id": 701, "hub_th": "ตรัง", "on_time": "tight", "waiting_sort": 40}
    done = {**FINE, "trip_id": 702, "hub_th": "กระบี่", "on_time": "done", "waiting_sort": 0}
    card = line.risk_message([tight, FINE, done], AS_OF, BOARD)
    body = str(card["contents"]["body"])
    assert card["altText"] == "รถทุกคันน่าจะทันรอบ"
    assert "ภูเก็ต" in body and "ทันรอบ" in body and "คัดครบ" in body
    assert "เฉียดรอบ" in body and "เหลือคัด 40 จาก 4,738 ชิ้น" in body
    assert "ไม่มีรถตัดรอบใน 3 ชั่วโมงข้างหน้า" in str(line.risk_message([], AS_OF, BOARD))


FLOOR = {
    "queues": {"unload": 31365, "induct": 7096, "manual_sort": 4},
    "heads": {"unload": 10, "induct": 4, "manual_sort": 2},
    "confirmed": [],
    "seen": 0,
}
WAITS = {"to_sort": 38637, "to_load": 89132}
PLAN = {
    "moves": [
        {"from_role": "unload", "to_role": "induct", "people": 2, "hours_before": 1.0, "hours_after": 0.7},
    ],
    "steps": [],
    "missed_before": 2270,
    "missed_after": 1629,
    "until": datetime(2026, 12, 13, 23, 0, tzinfo=BANGKOK),
}


def test_the_moves_card_says_who_what_it_saves_and_that_nothing_is_ordered():
    card = str(line.moves_message(PLAN, FLOOR, AS_OF, BOARD))
    assert "ควรย้าย 2 คนตอนนี้" in card and "ขนลง → ป้อนสายพาน" in card and "2,270 ชิ้น" in card and "1,629 ชิ้น" in card
    assert "ยังไม่ได้สั่งย้าย" in card
    same = str(line.moves_message({**PLAN, "missed_after": 2270}, FLOOR, AS_OF, BOARD))
    assert "2,270" not in same and "1 ชม." in same and "42 นาที" in same
    assert "คิวป้อนสายพาน จาก 1 ชม." in same and "ไม่ทำให้ของทันรถเพิ่มก่อน" in same
    assert "ไม่ทำให้ของทันรถเพิ่ม" not in card
    stuck = str(line.moves_message({**PLAN, "moves": [], "missed_after": 2270}, FLOOR, AS_OF, BOARD))
    assert "ยังไม่ต้องย้ายใคร" in stuck and "2,270" in stuck
    calm = str(line.moves_message({**PLAN, "moves": [], "missed_before": 0, "missed_after": 0}, FLOOR, AS_OF, BOARD))
    assert "ทันรถทุกคันถึง 23:00" in calm


def test_taking_people_from_the_longest_queue_is_explained_only_when_that_is_what_happens():
    why = "ขนลงมีของรอนานกว่า แต่ของต้องผ่านป้อนสายพานก่อนขึ้นรถ"
    assert why in str(line.moves_message(PLAN, FLOOR, AS_OF, BOARD))
    from_hand = {**PLAN, "moves": [{**PLAN["moves"][0], "from_role": "manual_sort"}]}
    assert why not in str(line.moves_message(from_hand, FLOOR, AS_OF, BOARD))
    short_yard = {**FLOOR, "queues": {**FLOOR["queues"], "unload": 100}}
    assert why not in str(line.moves_message(PLAN, short_yard, AS_OF, BOARD))


def test_the_queue_card_gives_people_and_time_at_each_stage():
    card = str(line.queue_message(FLOOR, WAITS, PLAN, AS_OF, BOARD)["contents"])
    assert "31,365 ชิ้น" in card and "10 คน อีกราว 4 ชม. 10 นาที" in card
    assert "7,096 ชิ้น" in card and "4 คน อีกราว 1 ชม." in card and "ควรย้ายใคร" in card
    idle = {**FLOOR, "heads": {**FLOOR["heads"], "unload": 0}}
    assert "ขนลงมีของรอ แต่ไม่มีคนทำ" in str(line.queue_message(idle, WAITS, PLAN, AS_OF, BOARD))
    quiet = {**FLOOR, "queues": {"unload": 2776, "induct": 344, "manual_sort": 2}, "heads": {"unload": 4, "induct": 3}}
    quiet["heads"]["manual_sort"] = 3
    calm = str(line.queue_message(quiet, {"to_sort": 3238, "to_load": 37319}, PLAN, AS_OF, BOARD))
    assert "4 คน อีกราว 55 นาที" in calm
    assert "3 คน ไม่ถึง 5 นาที" in calm


def test_the_queue_card_points_to_the_moves_only_when_there_are_some():
    stay = {**PLAN, "moves": [], "missed_before": 0, "missed_after": 0}
    card = str(line.queue_message(FLOOR, WAITS, stay, AS_OF, BOARD)["contents"])  # 4.2 hours wait at the doors
    assert "ควรย้ายใคร" not in card and "ทันรถทุกคันถึง 23:00" in card
    no_help = str(line.queue_message(FLOOR, WAITS, {**stay, "missed_before": 50}, AS_OF, BOARD)["contents"])
    assert "ควรย้ายใคร" not in no_help and "ย้ายคนไม่ได้ช่วย" in no_help


def test_the_queue_card_adds_up_to_what_the_shift_card_says_is_in_the_hub():
    card = str(line.queue_message(FLOOR, WAITS, PLAN, AS_OF, BOARD)["contents"]["body"])
    assert "127,769" in card and "บนสายพาน" in card and "172 ชิ้น" in card and "89,132 ชิ้น" in card
    assert 31365 + 7096 + 172 + 4 + 89132 == 127769
    nothing_on_it = {**WAITS, "to_sort": sum(FLOOR["queues"].values())}
    assert "บนสายพาน" not in str(line.queue_message(FLOOR, nothing_on_it, PLAN, AS_OF, BOARD))


def every_card():
    full = {**LATE, "on_time": "full", "left_behind": 481, "capacity": 4000}
    trucks = [LATE, STOPPED, full, {**LATE, "causes": []}, LATE, LATE]
    calm = {**PLAN, "moves": [], "missed_before": 0, "missed_after": 0}
    began = AS_OF - timedelta(minutes=45)
    yield line.answer_message(Recorder().ask("ถาม", "w"), BOARD)
    yield line.stop_message(began, AS_OF, 9, BOARD)
    yield line.back_message(began, AS_OF - timedelta(minutes=5), AS_OF, [], BOARD)
    yield line.report_message(REPORT, BOARD)
    yield line.report_message(
        {**REPORT, "as_of": AS_OF, "queues": FLOOR["queues"]}, BOARD, {"to_sort": 38637, "at_risk": 22}
    )
    for lang in ("th", "en"):
        yield line.alert_message(trucks, AS_OF, BOARD, lang, PLAN["moves"])
        yield line.risk_message([FINE, {**FINE, "on_time": "tight"}], AS_OF, BOARD, lang)
        yield line.risk_message([], AS_OF, BOARD, lang)
        for plan in (PLAN, calm, {**PLAN, "missed_after": 2270}):
            yield line.moves_message(plan, FLOOR, AS_OF, BOARD, lang)
            yield line.queue_message(FLOOR, WAITS, plan, AS_OF, BOARD, lang)


def test_every_card_is_one_line_accepts():
    """The rules that make LINE refuse a whole message; its own check needs a key."""
    for card in every_card():
        assert len(json.dumps(card["contents"]).encode()) < 30_000 and 0 < len(card["altText"]) <= 400
        for n in nodes(card["contents"]):
            if n.get("type") == "text":
                assert n["text"], n
            if action := n.get("action"):
                assert 0 < len(action["label"]) <= 20 and len(action.get("text", "")) <= 300
            assert isinstance(n.get("flex", 0), int)


def test_every_picture_a_card_names_is_served_by_the_app_and_light_enough():
    seen = {n["url"] for card in every_card() for n in nodes(card["contents"]) if n.get("type") == "image"}
    assert len(seen) == 6
    for url in seen:
        file = ROOT / "web/public" / url.removeprefix(f"{BOARD}/")
        assert file.read_bytes()[:2] == b"\xff\xd8" and file.stat().st_size < 300_000, file


def test_a_card_made_without_an_https_address_has_no_picture():
    card = line.risk_message([LATE], AS_OF, "http://localhost:8000")
    assert not [n for n in nodes(card["contents"]) if n.get("type") == "image"]


def test_every_text_reads_well_on_a_phone_in_a_bright_building():
    def light(color):
        parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    grounds = [light(line_ui.CARD), light(line_ui.RAISED)]
    for color in (line_ui.INK, line_ui.MUTE, line_ui.RED, line_ui.AMBER, line_ui.GREEN):
        assert min((light(color) + 0.05) / (ground + 0.05) for ground in grounds) >= 7, color
    assert (light(line_ui.ORANGE) + 0.05) / (light(line_ui.ON_ORANGE) + 0.05) >= 6
    sizes = {n["size"] for card in every_card() for n in nodes(card["contents"]) if n.get("type") == "text"}
    assert "xxs" not in sizes


def test_red_means_a_truck_or_the_line_is_failing_now():
    calm = {**PLAN, "moves": [], "missed_before": 0, "missed_after": 0}
    fine = {**REPORT, "as_of": AS_OF, "queues": FLOOR["queues"]}  # trucks left late, but none is at risk now
    for card in (
        line.risk_message([FINE, {**FINE, "on_time": "tight"}], AS_OF, BOARD),
        line.moves_message(calm, FLOOR, AS_OF, BOARD),
        line.queue_message(FLOOR, WAITS, PLAN, AS_OF, BOARD),
        line.report_message(fine, BOARD, {"to_sort": 38637, "at_risk": 0}),
    ):
        assert line_ui.RED not in str(card)
    assert line_ui.RED in str(line.risk_message([LATE], AS_OF, BOARD))


def test_cards_stay_within_line_limits():
    card = line.answer_message({**Recorder().ask("ถาม", "w"), "text": "ก" * 6000}, BOARD)
    assert len(card["altText"]) <= 400
    assert all(len(i["action"]["label"]) <= 20 for i in card["quickReply"]["items"])


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "BOT_TOKEN", "s3cret")
    monkeypatch.setattr(api, "_lookup", lambda as_of, hours, limit: [LATE, FINE, STOPPED])
    monkeypatch.setattr(api, "now", lambda: AS_OF)
    return TestClient(api.app)


AUTH = {"Authorization": "Bearer s3cret"}


def test_the_line_endpoints_do_not_exist_without_a_bot_token(client, monkeypatch):
    monkeypatch.setattr(api, "BOT_TOKEN", "")
    assert client.get("/api/line/alerts", headers=AUTH).status_code == 404
    assert client.post("/api/line/event", json={"event": {}}, headers=AUTH).status_code == 404


def test_the_line_endpoints_refuse_a_wrong_token(client):
    assert client.get("/api/line/alerts").status_code == 401
    assert client.get("/api/line/alerts", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_alerts_skip_the_trucks_already_sent(client):
    r = client.get("/api/line/alerts", headers=AUTH).json()
    assert r["trip_ids"] == [622, 640] and len(r["messages"]) == 1
    r = client.get("/api/line/alerts?skip=622,640", headers=AUTH).json()
    assert r == {"as_of": AS_OF.isoformat(), "trip_ids": [], "messages": []}
    assert client.get("/api/line/alerts?skip=abc", headers=AUTH).status_code == 422


def test_a_line_question_is_answered_and_counted_for_that_line_user(client, monkeypatch):
    asked = []

    def fake_run(question, as_of, hours, visitor):
        asked.append((question, as_of, visitor))
        return {"answer": {**Recorder().ask(question, visitor)}, "draft": "ย้ายคน 2 คน"}, "t"

    monkeypatch.setattr(api, "_run_ask", fake_run)
    r = client.post("/api/line/event", json={"event": text_event("รถไปเชียงใหม่ทันไหมคืนนี้")}, headers=AUTH)
    assert r.status_code == 200
    assert asked == [("รถไปเชียงใหม่ทันไหมคืนนี้", AS_OF, "line:U1")]
    assert r.json()["messages"][0]["altText"] == "รถไปเชียงใหม่เสี่ยงที่สุด ตัดรอบ 21:05"


def test_line_answers_for_the_same_moment_as_the_page(monkeypatch):
    monkeypatch.setenv("SORTDESK_CLOCK", "2026-12-13T20:40")
    assert api.now() == datetime(2026, 12, 13, 20, 40, tzinfo=BANGKOK)
    monkeypatch.setenv("SORTDESK_CLOCK", "2026-11-04T07:00/2026-11-18T07:00")
    before = datetime.now(BANGKOK)
    assert before - timedelta(minutes=1) < api.now() <= datetime.now(BANGKOK)


def test_a_long_alert_shows_five_trucks_and_counts_the_rest():
    trucks = [{**LATE, "trip_id": i, "hub_th": f"ปลายทาง{i}"} for i in range(8)]
    card = line.alert_message(trucks, AS_OF, BOARD)
    body = str(card["contents"]["body"])
    assert "ปลายทาง4" in body and "ปลายทาง5" not in body and "อีก 3 คัน" in body
    assert card["altText"].endswith("อีก 3 คันอยู่บนบอร์ด")


def test_an_alert_gives_the_first_cause_the_data_shows():
    stop = {
        "code": "sorter_down",
        "parcels": 900,
        "facts": {"from": "19:55", "to": None, "minutes": 45},
        "source": "kpi.sorter_outage",
    }
    absent = {**stop, "code": "short_staffed", "facts": {"role": "induct", "present": 4, "planned": 6}}
    card = str(line.alert_message([{**LATE, "causes": [stop, absent]}], AS_OF, BOARD))
    assert "เครื่องคัดแยกหยุดตั้งแต่ 19:55" in card and "4 จาก 6" not in card
    both = [{**LATE, "causes": [absent]}, {**STOPPED, "causes": [absent]}]
    assert str(line.alert_message(both, AS_OF, BOARD)).count("4 จาก 6") == 1  # a shared reason is said once


@pytest.fixture
def webhook(client, monkeypatch):
    """Calls the webhook the way LINE does; `sent` records what goes back to LINE."""
    sent = []

    def post(url, json, headers, timeout):
        sent.append((url, json, headers["Authorization"]))
        return httpx.Response(200, json={})

    def call(*events, secret="channel-secret", signature=None):
        body = json.dumps({"destination": "U0", "events": list(events)}, ensure_ascii=False).encode()
        signed = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
        headers = {"x-line-signature": signed if signature is None else signature}
        return client.post("/api/line/webhook", content=body, headers=headers)

    monkeypatch.setattr(api, "LINE_SECRET", "channel-secret")
    monkeypatch.setattr(api, "LINE_TOKEN", "channel-token")
    monkeypatch.setattr(api, "line_events", line_webhook.Seen())
    monkeypatch.setattr(api, "_run_ask", lambda q, as_of, hours, who: ({"answer": Recorder().ask(q, who)}, "t"))
    monkeypatch.setattr(line_webhook.httpx, "post", post)
    call.sent = sent
    return call


def test_the_webhook_replies_to_a_question(webhook):
    assert webhook(text_event("รถไปเชียงใหม่ทันไหมคืนนี้")).status_code == 200
    [typing, reply] = webhook.sent
    assert typing[0] == "https://api.line.me/v2/bot/chat/loading/start" and typing[1]["chatId"] == "U1"
    url, body, auth = reply
    assert (url, auth) == ("https://api.line.me/v2/bot/message/reply", "Bearer channel-token")
    assert body["replyToken"] == "r"
    assert body["messages"][0]["altText"] == "รถไปเชียงใหม่เสี่ยงที่สุด ตัดรอบ 21:05"


def test_the_console_verify_call_has_no_events_and_gets_200(webhook):
    assert webhook().status_code == 200 and webhook.sent == []


def test_the_webhook_refuses_a_call_line_did_not_sign(webhook):
    assert webhook(text_event("ช่วย"), secret="someone else").status_code == 401
    assert webhook(text_event("ช่วย"), signature="").status_code == 401
    assert webhook(text_event("ช่วย"), signature="ไม่ใช่".encode()).status_code == 401
    assert webhook.sent == []


def test_the_webhook_stops_reading_a_body_that_is_too_large(webhook, client, monkeypatch):
    monkeypatch.setattr(api, "WEBHOOK_MAX_BYTES", 10)

    def chunks():  # no content-length, so only counting can stop it
        for _ in range(3):
            yield b"x" * 8

    assert client.post("/api/line/webhook", content=chunks()).status_code == 413
    assert webhook(text_event("ช่วย")).status_code == 413


def test_the_webhook_does_not_exist_without_both_keys(webhook, monkeypatch):
    monkeypatch.setattr(api, "LINE_TOKEN", "")
    assert webhook(text_event("ช่วย")).status_code == 404


def test_an_event_line_delivers_twice_gets_one_reply(webhook):
    event = {**text_event("ช่วย"), "webhookEventId": "e1"}
    webhook(event)
    webhook({**event, "deliveryContext": {"isRedelivery": True}})
    assert [url.rsplit("/", 1)[1] for url, *_ in webhook.sent] == ["start", "reply"]


def test_an_event_whose_reply_failed_is_answered_when_line_delivers_it_again(webhook, monkeypatch):
    event = {**text_event("ช่วย"), "webhookEventId": "e1"}
    working = line_webhook.httpx.post
    monkeypatch.setattr(line_webhook.httpx, "post", lambda *_, **__: httpx.Response(400, text="Invalid reply token"))
    webhook(event)
    monkeypatch.setattr(line_webhook.httpx, "post", working)
    webhook(event)
    assert webhook.sent[-1][0].endswith("/message/reply")


def test_a_group_message_that_is_not_for_the_bot_sends_nothing(webhook):
    webhook(text_event("กินข้าวยัง", GROUP))
    assert webhook.sent == []


def test_a_question_that_fails_gets_a_try_again(webhook, monkeypatch):
    def down(*_):
        raise api.HTTPException(status_code=503)

    monkeypatch.setattr(api, "_run_ask", down)
    webhook(text_event("will Chiang Mai make it?"))
    assert webhook.sent[-1][1]["messages"] == [{"type": "text", "text": line_webhook.BUSY["en"]}]


def test_line_being_unreachable_does_not_break_the_webhook(webhook, monkeypatch):
    def unreachable(*_, **__):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(line_webhook.httpx, "post", unreachable)
    assert webhook(text_event("ช่วย")).status_code == 200


REPORT = {
    "shift_start": datetime(2026, 12, 13, 15, 0, tzinfo=BANGKOK),
    "shift_end": datetime(2026, 12, 13, 23, 0, tzinfo=BANGKOK),
    "as_of": datetime(2026, 12, 13, 23, 0, tzinfo=BANGKOK),
    "received": 70123,
    "dispatched": 51000,
    "backlog": 40321,
    "staffing_gaps": ["ป้อนสายพาน 4/6 คน"],
    "late_trucks": [
        {
            "trip_id": i,
            "destination": f"ปลายทาง{i}",
            "late_minutes": 25,
            "causes": [{"text": "ซอร์เตอร์หยุด 35 นาที", "source": "kpi.sorter_outage"}] if i else [],
        }
        for i in range(7)
    ],
    "full_trucks": [],
    "moves": [{"from_role": "manual_sort", "to_role": "induct", "people": 1}],
}


def test_the_shift_report_is_one_card_within_lines_limits():
    card = line.report_message(REPORT, BOARD)
    body = str(card["contents"]["body"])
    assert "จบกะบ่าย 15:00–23:00" in body and "+70,123" in body and "7 เที่ยว" in body
    assert "คัดมือ → ป้อนสายพาน 1 คน" in body
    assert "ปลายทาง4" in body and "ปลายทาง5" not in body and "อีก 2 คัน" in body
    assert "ข้อมูลที่มีไม่ได้บอกสาเหตุ" in body  # a late truck without a cause says so
    unknown = {**REPORT, "late_trucks": [{**t, "causes": []} for t in REPORT["late_trucks"][:3]]}
    assert str(line.report_message(unknown, BOARD)["contents"]["body"]).count("ไม่ได้บอกสาเหตุ") == 1
    assert len(card["altText"]) <= 400
    filled = {**REPORT, "staffing_gaps": ["ขนลง 4/6 คน (ย้ายมาเพิ่มแล้ว 2 คน)"]}
    filled_body = str(line.report_message(filled, BOARD)["contents"]["body"])
    assert "ขนลง 4/6'" in filled_body and "ย้ายมาเพิ่ม" not in filled_body  # the moves have their own row
    running = {**REPORT, "as_of": AS_OF}
    assert "กะ 15:00–23:00 ถึงตอนนี้" in line.report_message(running, BOARD)["altText"]
    quiet = str(line.report_message({**REPORT, "late_trucks": [], "moves": [], "staffing_gaps": []}, None)["contents"])
    assert quiet.count("ไม่มี") == 1 and "ตามแผน" not in quiet and "ย้ายคน" not in quiet


def test_the_running_shift_card_adds_up_and_does_not_hide_the_trucks_at_risk():
    running = {**REPORT, "as_of": AS_OF, "received": 65635, "dispatched": 0, "backlog": 127769, "late_trucks": []}
    running["queues"] = {"unload": 31365, "induct": 7096, "manual_sort": 4}
    card = line.report_message(running, BOARD, {"to_sort": 38637, "at_risk": 22})
    body = str(card["contents"]["body"])
    assert "62,134" in body and "+65,635" in body  # 62,134 + 65,635 is what is in the hub
    assert "31,365 ชิ้น" in body and "7,272 ชิ้น" in body and "89,132 ชิ้น" in body
    assert 31365 + 7272 + 89132 == 127769
    assert "22 คัน" in body and "ดูรถเสี่ยง" in body


def test_a_shift_that_has_just_begun_does_not_say_the_same_total_twice():
    begun = {**REPORT, "as_of": AS_OF, "received": 0, "dispatched": 0, "backlog": 40557, "late_trucks": []}
    begun["queues"] = {"unload": 2776, "induct": 344, "manual_sort": 2}
    body = str(line.report_message(begun, BOARD, {"to_sort": 3238, "at_risk": 0})["contents"]["body"])
    assert "ยังไม่มีของเข้าหรือออก" in body and "ค้างมาก่อน" not in body and body.count("40,557") == 1


def test_a_confirmed_message_goes_out_word_for_word_with_when_it_was_confirmed():
    sent = line.confirmed_message("ณ 20:40 ขอให้ย้ายคัดมือ 1 คนไปป้อนสายพาน", AS_OF)
    assert sent["text"].startswith("ณ 20:40 ขอให้ย้ายคัดมือ 1 คนไปป้อนสายพาน\n")
    assert "20:40 น." in sent["text"] and "ข้อมูลจำลอง" in sent["text"]


def test_a_confirmed_message_from_a_hubs_own_data_does_not_call_it_simulated():
    sent = line.confirmed_message("ย้ายคัดมือ 1 คนไปป้อนสายพาน", AS_OF, own_data=True)
    assert sent["text"] == "ย้ายคัดมือ 1 คนไปป้อนสายพาน\n\nหัวหน้ากะยืนยันเมื่อ 20:40 น."


def test_n8n_gets_the_unsent_messages_and_reports_them_sent(client, monkeypatch):
    row = {"outbox_id": 4, "message": "ย้าย 1 คน", "approved_at": AS_OF, "retry_key": "k"}
    marked = []
    monkeypatch.setattr(api.outbox, "unsent", lambda: [row])
    monkeypatch.setattr(api.outbox, "mark_sent", lambda i: marked.append(i) or True)
    monkeypatch.setattr(api, "_own_data", lambda: False)
    [got] = client.get("/api/line/outbox", headers=AUTH).json()
    assert (got["outbox_id"], got["retry_key"]) == (4, "k") and got["messages"][0]["text"].startswith("ย้าย 1 คน")
    assert client.post("/api/line/outbox/4/sent", headers=AUTH).json() == {"marked": True} and marked == [4]


def test_line_asks_whether_the_hubs_own_files_are_loaded(client, monkeypatch):
    monkeypatch.setattr(api, "_own_data", lambda: True)
    [reply] = api._line_reply(text_event("help"))
    assert "simulated data" not in reply["text"]
    row = {"outbox_id": 4, "message": "ย้าย 1 คน", "approved_at": AS_OF, "retry_key": "k"}
    monkeypatch.setattr(api.outbox, "unsent", lambda: [row])
    [got] = client.get("/api/line/outbox", headers=AUTH).json()
    assert "ข้อมูลจำลอง" not in got["messages"][0]["text"]


def test_the_sending_endpoints_need_the_token_too(client):
    assert client.get("/api/line/outbox").status_code == 401
    assert client.post("/api/line/outbox/4/sent").status_code == 401
    assert client.get("/api/line/summary").status_code == 401


@pytest.mark.db
def test_a_confirmed_message_is_offered_until_it_is_marked_and_keeps_its_retry_key():
    dsn = os.environ.get("SORTDESK_DSN", "postgresql://postgres:postgres@localhost:5432/sortdesk")
    try:
        admin = psycopg.connect(dsn, autocommit=True)
        admin.execute("select 1 from app.outbox limit 1")
    except psycopg.Error as exc:
        pytest.skip(f"no database: {type(exc).__name__}")
    mine = lambda: [r for r in outbox.unsent(1000) if r["outbox_id"] == made]  # noqa: E731
    try:
        made = outbox.add("test-line-send", "ทดสอบ")
        [first], [again] = mine(), mine()
        assert first["message"] == "ทดสอบ" and first["retry_key"] == again["retry_key"]
        assert uuid.UUID(first["retry_key"])
        assert outbox.mark_sent(made) is True and mine() == []
        assert outbox.mark_sent(made) is False
        admin.execute(
            "update app.outbox set sent_at = null, approved_at = now() - interval '13 hours' where outbox_id = %s",
            (made,),
        )
        assert mine() == []  # too old to be news, and LINE would soon forget the key
    finally:
        admin.execute("delete from app.outbox where thread_id = 'test-line-send'")
        admin.close()


@pytest.mark.db
def test_the_report_is_about_the_last_shift_that_ended(client, monkeypatch):
    monkeypatch.setattr(api, "now", lambda: datetime(2026, 12, 1, 23, 0, tzinfo=BANGKOK))
    got = client.get("/api/line/summary", headers=AUTH)
    if got.status_code == 503:
        pytest.skip("no database with the KPI models")
    assert got.json()["shift_end"] == "2026-12-01T23:00:00+07:00"
    assert "สรุปกะ 15:00–23:00" in got.json()["messages"][0]["altText"]
    monkeypatch.setattr(api, "now", lambda: datetime(2026, 12, 1, 22, 59, tzinfo=BANGKOK))
    assert client.get("/api/line/summary", headers=AUTH).json()["shift_end"] == "2026-12-01T15:00:00+07:00"


class FakeLine:
    """LINE's rich menu endpoints, as far as line_menu uses them."""

    def __init__(self):
        self.menus, self.pictures, self.default, self.calls = {}, {}, None, []

    def __call__(self, request):
        path, method = request.url.path.removeprefix("/v2/bot"), request.method
        self.calls.append((method, path))
        if path == "/richmenu/list":
            return httpx.Response(200, json={"richmenus": [{"richMenuId": i, **m} for i, m in self.menus.items()]})
        if path == "/user/all/richmenu":
            return httpx.Response(200, json={"richMenuId": self.default}) if self.default else httpx.Response(404)
        if path == "/richmenu":
            made = f"m{len(self.calls)}"
            self.menus[made] = json.loads(request.content)
            return httpx.Response(200, json={"richMenuId": made})
        which = path.split("/")[-2] if path.endswith("/content") else path.split("/")[-1]
        if path.endswith("/content"):
            assert request.url.host == "api-data.line.me"
            self.pictures[which] = request.content
        elif method == "DELETE":
            del self.menus[which]
        else:
            assert which in self.pictures  # LINE refuses a default menu that has no picture
            self.default = which
        return httpx.Response(200, json={})


@pytest.fixture
def rich_menus(monkeypatch):
    fake, real = FakeLine(), httpx.Client
    monkeypatch.delenv("LINE_API_URL", raising=False)
    monkeypatch.setattr(line_menu.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(fake), **kw))
    return fake


def test_the_menu_is_set_once_and_replaced_when_it_changes(rich_menus):
    rich_menus.menus["other"] = {"name": "made by hand"}
    assert line_menu.ensure("t", BOARD) is True
    first = rich_menus.default
    rich_menus.calls.clear()
    assert line_menu.ensure("t", BOARD) is False
    assert all(method == "GET" for method, _ in rich_menus.calls)
    assert line_menu.ensure("t", "https://elsewhere.example") is True
    assert set(rich_menus.menus) == {"other", rich_menus.default} and rich_menus.default != first


def test_the_menus_tiles_cover_the_picture_and_say_what_the_bot_knows():
    made, head = line_menu.menu(BOARD), line_menu.PICTURE.read_bytes()
    frame = head.index(b"\xff\xc0")  # where a JPEG keeps its height and width
    size = int.from_bytes(head[frame + 7 : frame + 9]), int.from_bytes(head[frame + 5 : frame + 7])
    assert size == (made["size"]["width"], made["size"]["height"])
    assert len(head) <= 1_000_000 and len(made["chatBarText"]) <= 14
    boxes = [a["bounds"] for a in made["areas"]]
    assert sum(b["width"] * b["height"] for b in boxes) == line_menu.WIDTH * line_menu.HEIGHT
    said = [a["action"]["text"] for a in made["areas"] if a["action"]["type"] == "message"]
    assert said == list(line.ASKS["th"].values())
    assert [line.card_of(question.read(text), text) for text in said] == list(line.ASKS["th"])


def test_a_menu_line_refuses_does_not_stop_the_app(monkeypatch):
    real = httpx.Client
    refuse = httpx.MockTransport(lambda request: httpx.Response(401, json={"message": "no"}))
    monkeypatch.setattr(line_menu.httpx, "Client", lambda **kw: real(transport=refuse, **kw))
    line_menu.ensure_quietly("t", BOARD)


@pytest.mark.db
@pytest.mark.parametrize("card", list(line.CARDS))
def test_every_card_can_be_made_from_the_real_tables(card):
    try:
        made = api._line_card(card, "th", datetime(2026, 12, 1, 20, 40, tzinfo=BANGKOK))
    except psycopg.Error as exc:
        pytest.skip(f"no database with the KPI models: {type(exc).__name__}")
    assert made["type"] == "flex" and "20:40" in str(made["contents"]["body"])
    json.dumps(made)  # goes to LINE as it is
