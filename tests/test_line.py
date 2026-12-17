"""The LINE chat: which events get a reply, what the cards hold, and who may call the endpoints."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sortdesk_app import api, line, tools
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
    def __init__(self):
        self.asked = []

    def ask(self, question, who):
        self.asked.append((question, who))
        return {
            "question": question,
            "as_of": AS_OF.isoformat(),
            "text": "รถไปเชียงใหม่เสี่ยงที่สุด ตัดรอบ 21:05",
            "numbers": [{"value": "21:05", "source": "kpi.truck.cutoff · รถไปเชียงใหม่"}],
            "draft": None,
        }

    def alerts(self, lang):
        return line.alert_message([LATE], AS_OF, BOARD, lang)

    def reply(self, event):
        return line.messages_for(event, self.ask, self.alerts, BOARD)


GROUP = {"type": "group", "groupId": "C9", "userId": "U1"}


def test_a_question_in_a_one_to_one_chat_gets_a_card_with_its_sources():
    bot = Recorder()
    [card] = bot.reply(text_event("รถคันไหนเสี่ยง"))
    assert bot.asked == [("รถคันไหนเสี่ยง", "line:U1")]
    assert card["type"] == "flex" and card["altText"].startswith("รถไปเชียงใหม่")
    body = str(card["contents"]["body"])
    assert "ที่มาของตัวเลข" in body and "kpi.truck.cutoff" in body and "ณ 20:40 น." in body
    assert card["contents"]["footer"]["contents"][0]["action"]["uri"] == BOARD
    assert len(card["quickReply"]["items"]) == 4


def test_the_team_talking_in_a_group_gets_no_reply():
    bot = Recorder()
    assert bot.reply(text_event("กินข้าวยัง", GROUP)) == []
    assert bot.asked == []


def test_a_tag_in_a_group_is_cut_out_of_the_question():
    bot = Recorder()
    tag = [{"index": 0, "length": 9, "userId": "Ubot", "isSelf": True}]
    bot.reply(text_event("@sortdesk รถคันไหนเสี่ยง", GROUP, tag))
    assert bot.asked == [("รถคันไหนเสี่ยง", "line:U1")]


def test_a_tag_of_someone_else_is_not_a_question_for_the_bot():
    bot = Recorder()
    other = [{"index": 0, "length": 4, "userId": "U2"}]
    assert bot.reply(text_event("@Pim รถคันไหนเสี่ยง", GROUP, other)) == []


def test_a_slash_in_a_group_reaches_the_bot():
    bot = Recorder()
    bot.reply(text_event("/รถคันไหนเสี่ยง", GROUP))
    assert bot.asked == [("รถคันไหนเสี่ยง", "line:U1")]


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
    assert expect in reply["text"] and "LINE_ALERT_TO" in reply["text"]


def test_help_answers_in_the_language_asked():
    [th] = Recorder().reply(text_event("วิธีใช้"))
    [en] = Recorder().reply(text_event("help"))
    assert "ข้อมูลจำลอง" in th["text"] and "simulated data" in en["text"]


def test_alerts_on_demand_show_the_card_or_say_nothing_is_late():
    bot = Recorder()
    [card] = bot.reply(text_event("แจ้งเตือน"))
    assert card["altText"] == "รถเสี่ยงไม่ทันตัดรอบ: เชียงใหม่ 21:05"
    bot.alerts = lambda lang: None
    [none] = bot.reply(text_event("alerts"))
    assert none["text"] == line.WORDS["en"]["no_alert"]


def test_a_sticker_gets_a_note_in_a_chat_and_nothing_in_a_group():
    sticker = {**text_event("x"), "message": {"type": "sticker", "id": "2"}}
    assert Recorder().reply(sticker)[0]["text"] == line.WORDS["th"]["only_text"]
    assert Recorder().reply({**sticker, "source": GROUP}) == []


def test_a_new_friend_gets_the_help_and_a_new_group_a_greeting():
    assert "ข้อมูลจำลอง" in Recorder().reply({"type": "follow", "replyToken": "r", "source": {}})[0]["text"]
    assert "sortdesk" in Recorder().reply({"type": "join", "replyToken": "r", "source": GROUP})[0]["text"]


def test_events_without_a_reply_token_are_ignored():
    assert Recorder().reply({"type": "unfollow", "source": {"type": "user", "userId": "U1"}}) == []
    assert Recorder().reply({**text_event("hi"), "replyToken": None}) == []


def test_only_late_and_stopped_trucks_are_pushed():
    assert line.at_risk([LATE, FINE, STOPPED]) == [LATE, STOPPED]


def test_one_alert_card_lists_every_truck():
    card = line.alert_message([LATE, STOPPED], AS_OF, BOARD)
    body = str(card["contents"]["body"])
    assert "เชียงใหม่" in body and "ตัดรอบ 21:05" in body and "คาดว่าคัดเสร็จ 22:19" in body
    assert "รอคัด 1,259 ชิ้น" in body and "สายพานหยุด" in body
    assert card["altText"] == "รถเสี่ยงไม่ทันตัดรอบ: เชียงใหม่ 21:05, ขอนแก่น 21:05"
    en = line.alert_message([LATE], AS_OF, None, "en")
    assert "Chiang Mai" in str(en["contents"]["body"]) and "footer" not in en["contents"]


def test_cards_stay_within_line_limits():
    long = {
        **Recorder().ask("ถาม", "w"),
        "text": "ก" * 6000,
        "numbers": [{"value": str(i), "source": "s"} for i in range(9)],
    }
    card = line.answer_message(long, BOARD)
    assert len(card["altText"]) <= 400
    assert "และอีก 3 รายการบนบอร์ด" in str(card["contents"]["body"])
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
    r = client.post("/api/line/event", json={"event": text_event("รถคันไหนเสี่ยง")}, headers=AUTH)
    assert r.status_code == 200
    assert asked == [("รถคันไหนเสี่ยง", AS_OF, "line:U1")]
    assert r.json()["messages"][0]["altText"] == "รถไปเชียงใหม่เสี่ยงที่สุด ตัดรอบ 21:05"


def test_the_demo_clock_replays_its_stretch_through_the_day(monkeypatch):
    monkeypatch.setenv("SORTDESK_DEMO_LOOP", "2026-12-13T19:50/2026-12-13T22:30")
    at = api.now()
    assert datetime(2026, 12, 13, 19, 50, tzinfo=BANGKOK) <= at < datetime(2026, 12, 13, 22, 30, tzinfo=BANGKOK)
    real = datetime.now(BANGKOK)
    assert (at.hour * 60 + at.minute - (19 * 60 + 50)) % 160 == (
        real.hour * 60 + real.minute
    ) % 160 or real.second >= 59
    monkeypatch.delenv("SORTDESK_DEMO_LOOP")
    assert api.now().date() == datetime.now(BANGKOK).date()


def test_a_long_alert_shows_five_trucks_and_counts_the_rest():
    trucks = [{**LATE, "trip_id": i, "hub_th": f"ปลายทาง{i}"} for i in range(8)]
    card = line.alert_message(trucks, AS_OF, BOARD)
    body = str(card["contents"]["body"])
    assert "ปลายทาง4" in body and "ปลายทาง5" not in body and "และอีก 3 คัน" in body
    assert card["altText"].endswith("และอีก 3 คัน ดูได้บนบอร์ด")
