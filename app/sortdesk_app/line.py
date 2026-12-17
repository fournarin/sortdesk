"""Turns LINE events into LINE messages, so the chat can be tested without LINE or n8n.

n8n receives the webhook, checks LINE's signature and sends the reply. It hands each event
here as it came from LINE; what comes back is the `messages` list of a LINE reply, empty
when the bot should stay quiet. Message objects follow the Messaging API reference:
https://developers.line.biz/en/reference/messaging-api/#message-objects
"""

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from .agent import lang_of
from .assistant import Number
from .tools import TripRisk

Message = dict[str, Any]
Asker = Callable[[str, str], dict[str, Any]]  # (question, who) -> the /api/ask answer

ORANGE, RED, INK, MUTE, FAINT = "#e8620f", "#dc4a4f", "#171717", "#525252", "#737373"
# LINE's own limits: 5,000 characters of text, 400 of altText, 20 of a quick reply label
TEXT_MAX, ALT_MAX = 5000, 400
SHOWN_NUMBERS = 6
SHOWN_TRUCKS = 5

WORDS: dict[str, dict[str, str]] = {
    "th": {
        "brand": "sortdesk · ข้อมูลจำลอง",
        "at": "ณ {0} น.",
        "sources": "ที่มาของตัวเลข",
        "more": "และอีก {0} รายการบนบอร์ด",
        "more_trucks": "และอีก {0} คัน ดูได้บนบอร์ด",
        "open": "เปิดบอร์ด",
        "alert_title": "รถเสี่ยงไม่ทันตัดรอบ",
        "alert_alt": "รถเสี่ยงไม่ทันตัดรอบ: {0}",
        "cutoff": "ตัดรอบ {0}",
        "finish": "คาดว่าคัดเสร็จ {0}",
        "stopped": "สายพานหยุด ยังประมาณเวลาเสร็จไม่ได้",
        "waiting": "รอคัด {0} ชิ้น",
        "help": (
            "ถามเรื่องรถและคิวของกะนี้ได้เลยครับ เช่น รถคันไหนเสี่ยงที่สุด หรือ รถไปเชียงใหม่รอคัดกี่ชิ้น\n\n"
            "พิมพ์ แจ้งเตือน เพื่อดูรถที่เสี่ยงตอนนี้\n"
            "พิมพ์ ไอดี เพื่อดูรหัสห้องนี้ ใช้ตั้งให้แจ้งเตือนเข้าห้องนี้\n\n"
            "ตัวเลขทั้งหมดมาจากข้อมูลจำลอง ไม่ใช่ข้อมูลจริงของศูนย์ใด"
        ),
        "hello_group": "สวัสดีครับ ผม sortdesk แท็กชื่อผมแล้วถามเรื่องรถหรือคิวได้เลย หรือพิมพ์ /ช่วย เพื่อดูวิธีใช้",
        "id": "รหัสของห้องนี้คือ\n{0}\n\nใส่ค่านี้ใน LINE_ALERT_TO ของ n8n แล้วแจ้งเตือนจะเข้าห้องนี้",
        "no_alert": "ตอนนี้ยังไม่มีรถที่เสี่ยงไม่ทันตัดรอบครับ",
        "only_text": "ตอนนี้ผมอ่านได้แค่ข้อความครับ ลองพิมพ์คำถามมาแทนได้เลย",
    },
    "en": {
        "brand": "sortdesk · simulated data",
        "at": "as of {0}",
        "sources": "Where the numbers come from",
        "more": "and {0} more on the board",
        "more_trucks": "and {0} more trucks on the board",
        "open": "Open the board",
        "alert_title": "Trucks at risk of missing cut-off",
        "alert_alt": "At risk of missing cut-off: {0}",
        "cutoff": "cut-off {0}",
        "finish": "sorted by about {0}",
        "stopped": "the sorter has stopped, no finish time yet",
        "waiting": "{0} parcels waiting",
        "help": (
            "Ask about this shift's trucks and queues, for example: which truck is most at risk, "
            "or how many parcels the Chiang Mai truck still has waiting.\n\n"
            "Send alerts to see the trucks at risk now.\n"
            "Send id to get this chat's ID, for sending alerts here.\n\n"
            "Every number comes from simulated data, not from a real hub."
        ),
        "hello_group": "Hi, I'm sortdesk. Tag me with a question about trucks or queues, or send /help.",
        "id": "This chat's ID is\n{0}\n\nPut it in n8n's LINE_ALERT_TO to send alerts here.",
        "no_alert": "No truck is at risk of missing its cut-off right now.",
        "only_text": "I can only read text for now. Try typing your question.",
    },
}
# what a quick-reply button shows, and the question it sends
QUICK_LABELS = {
    "th": ["รถคันไหนเสี่ยงที่สุด", "คิวป้อนสายพานกี่ชิ้น", "ตอนนี้มีคนขนลงกี่คน", "แจ้งเตือน"],
    "en": ["Most at-risk truck", "Parcels on induct", "People unloading", "alerts"],
}
QUICK_QUESTIONS = {
    "th": ["รถคันไหนเสี่ยงที่สุด", "ตอนนี้คิวป้อนสายพานมีกี่ชิ้น", "ตอนนี้มีคนขนลงกี่คน", "แจ้งเตือน"],
    "en": [
        "Which truck is most at risk of missing its cut-off?",
        "How many parcels are waiting for induct?",
        "How many people are unloading right now?",
        "alerts",
    ],
}
COMMANDS = {
    "help": {"help", "ช่วย", "วิธีใช้", "เมนู", "menu", "?"},
    "id": {"id", "ไอดี", "รหัส", "groupid", "userid"},
    "alerts": {"alerts", "alert", "แจ้งเตือน", "เตือน"},
}


def _hhmm(value: str | datetime | None) -> str:
    if value is None:
        return "-"
    ts = datetime.fromisoformat(value) if isinstance(value, str) else value
    return ts.strftime("%H:%M")


def _quick(lang: str) -> dict[str, Any]:
    labels, texts = QUICK_LABELS[lang], QUICK_QUESTIONS[lang]
    return {
        "items": [
            {"type": "action", "action": {"type": "message", "label": label[:20], "text": text}}
            for label, text in zip(labels, texts, strict=True)
        ]
    }


def _text(text: str, lang: str) -> Message:
    return {"type": "text", "text": text[:TEXT_MAX], "quickReply": _quick(lang)}


def _header(lang: str, as_of: str | None) -> dict[str, Any]:
    words = WORDS[lang]
    row: list[dict[str, Any]] = [{"type": "text", "text": words["brand"], "size": "xs", "color": FAINT, "flex": 1}]
    if as_of:
        row.append(
            {"type": "text", "text": words["at"].format(_hhmm(as_of)), "size": "xs", "color": FAINT, "align": "end"}
        )
    return {"type": "box", "layout": "horizontal", "contents": row}


def _footer(lang: str, board_url: str | None) -> dict[str, Any] | None:
    if not board_url:
        return None
    return {
        "type": "box",
        "layout": "vertical",
        "contents": [
            {
                "type": "button",
                "style": "link",
                "height": "sm",
                "color": ORANGE,
                "action": {"type": "uri", "label": WORDS[lang]["open"], "uri": board_url},
            }
        ],
    }


def _bubble(body: list[dict[str, Any]], lang: str, as_of: str | None, board_url: str | None) -> dict[str, Any]:
    bubble: dict[str, Any] = {
        "type": "bubble",
        "size": "mega",
        "body": {"type": "box", "layout": "vertical", "spacing": "md", "contents": [_header(lang, as_of), *body]},
    }
    footer = _footer(lang, board_url)
    if footer:
        bubble["footer"] = footer
    return bubble


def answer_message(answer: dict[str, Any], board_url: str | None) -> Message:
    """One card: the answer, then where each number comes from."""
    lang = lang_of(answer["question"])
    words = WORDS[lang]
    # a draft for the team waits for the shift lead on the board; LINE only gets the answer
    text = answer["text"]
    body: list[dict[str, Any]] = [{"type": "text", "text": text[:2000], "wrap": True, "size": "sm", "color": INK}]
    numbers: list[Number] = answer.get("numbers") or []
    if numbers:
        rows: list[dict[str, Any]] = [
            {
                "type": "box",
                "layout": "baseline",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "text": n["value"], "size": "xs", "weight": "bold", "color": INK, "flex": 2},
                    {"type": "text", "text": n["source"], "size": "xxs", "color": MUTE, "wrap": True, "flex": 7},
                ],
            }
            for n in numbers[:SHOWN_NUMBERS]
        ]
        if len(numbers) > SHOWN_NUMBERS:
            more = words["more"].format(len(numbers) - SHOWN_NUMBERS)
            rows.append({"type": "text", "text": more, "size": "xxs", "color": FAINT})
        body += [
            {"type": "separator", "margin": "md"},
            {"type": "text", "text": words["sources"], "size": "xxs", "color": FAINT, "margin": "md"},
            {"type": "box", "layout": "vertical", "spacing": "xs", "contents": rows},
        ]
    return {
        "type": "flex",
        "altText": text[:ALT_MAX],
        "contents": _bubble(body, lang, answer.get("as_of"), board_url),
        "quickReply": _quick(lang),
    }


def at_risk(trips: list[TripRisk]) -> list[TripRisk]:
    """The trucks worth a push message: estimated to miss the cut-off, or held up by a stopped sorter."""
    return [t for t in trips if t.get("on_time") in ("late", "stopped")]


def alert_message(trips: list[TripRisk], as_of: datetime, board_url: str | None, lang: str = "th") -> Message:
    """One card for every truck in `trips`, so a check that finds three trucks costs one message."""
    words = WORDS[lang]
    hub = "hub_en" if lang == "en" else "hub_th"
    rows: list[dict[str, Any]] = []
    for i, trip in enumerate(trips[:SHOWN_TRUCKS]):
        waiting = words["waiting"].format(f"{trip['waiting_sort']:,}")
        late = (
            words["stopped"]
            if trip.get("on_time") == "stopped"
            else words["finish"].format(_hhmm(trip.get("sorted_by")))
        )
        rows += [
            *([{"type": "separator"}] if i else []),
            {
                "type": "box",
                "layout": "horizontal",
                "contents": [
                    {"type": "text", "text": trip[hub], "weight": "bold", "size": "sm", "color": INK, "flex": 1},  # type: ignore[literal-required]
                    {
                        "type": "text",
                        "text": words["cutoff"].format(_hhmm(trip["cutoff"])),
                        "size": "sm",
                        "color": RED,
                        "align": "end",
                    },
                ],
            },
            {
                "type": "text",
                "text": f"{late} · {waiting}",
                "size": "xs",
                "color": MUTE,
                "wrap": True,
            },
        ]
    if len(trips) > SHOWN_TRUCKS:
        more = words["more_trucks"].format(len(trips) - SHOWN_TRUCKS)
        rows.append({"type": "text", "text": more, "size": "xs", "color": FAINT})
    title = {"type": "text", "text": words["alert_title"], "weight": "bold", "size": "md", "color": RED}
    names = ", ".join(f"{t[hub]} {_hhmm(t['cutoff'])}" for t in trips[:SHOWN_TRUCKS])  # type: ignore[literal-required]
    if len(trips) > SHOWN_TRUCKS:
        names += " " + words["more_trucks"].format(len(trips) - SHOWN_TRUCKS)
    return {
        "type": "flex",
        "altText": words["alert_alt"].format(names)[:ALT_MAX],
        "contents": _bubble([title, *rows], lang, as_of.isoformat(), board_url),
        "quickReply": _quick(lang),
    }


def _mentioned(message: dict[str, Any]) -> bool:
    return any(m.get("isSelf") for m in (message.get("mention") or {}).get("mentionees", []))


def _without_mentions(message: dict[str, Any]) -> str:
    """The text with every @mention cut out, so "@sortdesk รถคันไหนเสี่ยง" asks "รถคันไหนเสี่ยง"."""
    text: str = message.get("text", "")
    for m in sorted((message.get("mention") or {}).get("mentionees", []), key=lambda m: -m.get("index", 0)):
        start, length = m.get("index", 0), m.get("length", 0)
        text = text[:start] + text[start + length :]
    return text.strip()


def _command(text: str) -> str | None:
    word = text.strip().lstrip("/").strip().lower()
    return next((name for name, words in COMMANDS.items() if word in words), None)


def chat_id(source: dict[str, Any]) -> str:
    """Where a push to this chat goes: the group, the room, or the user."""
    return str(source.get("groupId") or source.get("roomId") or source.get("userId") or "")


def messages_for(
    event: dict[str, Any],
    ask: Asker,
    alerts: Callable[[str], Message | None],
    board_url: str | None,
) -> list[Message]:
    """What to reply to one LINE event; an empty list means stay quiet.

    In a group the bot answers only when it is tagged or the message starts with "/", so it
    does not reply to every message the team sends each other.
    """
    source = event.get("source") or {}
    in_group = source.get("type") in ("group", "room")
    kind = event.get("type")
    if kind == "follow":
        return [_text(WORDS["th"]["help"], "th")]
    if kind == "join":
        return [_text(WORDS["th"]["hello_group"], "th")]
    if kind != "message" or not event.get("replyToken"):
        return []
    message = event.get("message") or {}
    if message.get("type") != "text":
        return [] if in_group else [_text(WORDS["th"]["only_text"], "th")]
    raw = message.get("text", "")
    if in_group and not (_mentioned(message) or raw.lstrip().startswith("/")):
        return []
    text = re.sub(r"\s+", " ", _without_mentions(message)).strip()
    if in_group:
        text = text.lstrip("/").strip()
    if not text:
        return [_text(WORDS["th"]["help"], "th")]
    lang = lang_of(text)
    command = _command(text)
    if command == "help":
        return [_text(WORDS[lang]["help"], lang)]
    if command == "id":
        return [_text(WORDS[lang]["id"].format(chat_id(source)), lang)]
    if command == "alerts":
        card = alerts(lang)
        return [card] if card else [_text(WORDS[lang]["no_alert"], lang)]
    who = f"line:{source.get('userId') or chat_id(source)}"
    return [answer_message(ask(text[:500], who), board_url)]
