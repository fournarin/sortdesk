"""Turns LINE events into LINE messages, so the chat can be tested without LINE or n8n.

An event comes in as LINE sent it, from the app's own webhook or from n8n; what comes back is the
`messages` list of a LINE reply, empty when the bot should stay quiet. The menu under the chat sends
the same words a person could type (COMMANDS), so the two can't drift apart. Message objects follow
the Messaging API reference:
https://developers.line.biz/en/reference/messaging-api/#message-objects
"""

import re
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, Literal, NotRequired, TypeVar

from typing_extensions import TypedDict

from . import line_ui as ui
from . import question
from .agent import BANGKOK, ROLE_IN, Floor, lang_of, list_moves, span, stopped_words
from .assistant import Number
from .causes import words as cause_words
from .planner import ROLES, Move, Plan, hours_at
from .summary import Summary
from .tools import TripRisk, Waiting

Message = dict[str, Any]
K = TypeVar("K", bound=str)
Card = Literal["risk", "moves", "queue", "shift"]
Asker = Callable[[str, str], dict[str, Any]]  # (question, who) -> the /api/ask answer
Cards = Callable[[Card, str], Message]  # (which, language) -> the card as it is right now

# LINE's own limits: 5,000 characters of text, 400 of altText
TEXT_MAX, ALT_MAX = 5000, 400
# the pictures at the top of the cards, web/public/line; a new picture needs a new name, because LINE keeps the old
PICTURES = "line/{0}-2.jpg"
SHIFTS = {"07:00": "กะเช้า", "15:00": "กะบ่าย", "23:00": "กะดึก"}  # by when they start, as on the page
SHOWN_TRUCKS = 5
SHOWN_NEXT = 3

WORDS: dict[str, dict[str, str]] = {
    "th": {
        "at": "{0} น.",
        "sources": "ดูจาก {0}",
        "more_trucks": "อีก {0} คันอยู่บนบอร์ด",
        "open": "เปิดบอร์ด",
        "risk_label": "ของไม่ทันรอบ",
        "stopped_label": "รอเครื่องคัดแยก",
        "stopped_alt": "เครื่องคัดแยกหยุดอยู่ รถ {0} คันยังมีของรอคัด: {1}",
        "stopped_figure": "หยุดตั้งแต่ {0}",
        "stopped_moves": "ย้ายคนตอนนี้ไม่ทำให้ของทันรถเพิ่ม",
        "stopped_later": "พอเครื่องเดินแล้วค่อยย้าย",
        "stopped_queue": "คิวจะยังไม่ลดจนกว่าเครื่องจะเดิน",
        "trucks": "{0} คัน",
        "first_cutoff": "ตัดรอบ",
        "in": "อีก {0}",
        "risk_alt": "รถ {0} คันมีของไม่ทันรอบ: {1}",
        "risk_because": "สาเหตุหลัก",
        "late": "ช้า {0}",
        "sorted_by": "เสร็จราว {0}",
        "unsorted": "เหลือคัด {0} จาก {1} ชิ้น",
        "stopped": "รอเครื่องคัดแยก",
        "full": "รถเต็ม",
        "left": "ขึ้นรถไม่ได้ราว {0} ชิ้น",
        "ask_why": "ทำไมรถไป{0}ไม่ทัน",
        "who": "ควรย้ายใคร",
        "calm_title": "รถทุกคันน่าจะทันรอบ",
        "calm_free": "ไม่มีรถออกในช่วงนี้",
        "calm_none": "ไม่มีรถตัดรอบใน 3 ชั่วโมงข้างหน้า",
        "done": "คัดครบ",
        "tight": "เฉียดรอบ",
        "ok": "ทันรอบ",
        "all_sorted": "คัดครบ {0} ชิ้น",
        "coming": "รอของเข้าอีก {0} ชิ้น",
        "moves_title": "ควรย้าย {0} คนตอนนี้",
        "moves_needed": "ควรย้าย",
        "moves_missed": "ไม่ทันรถ ถึง {0}",
        "moves_none": "ตอนนี้ยังไม่ต้องย้ายใคร",
        "moves_no_help": "ของราว {0} ชิ้นน่าจะไม่ทันรถถึง {1} แต่ย้ายคนไม่ได้ช่วยให้ทันขึ้น",
        "moves_on_time": "ของที่รอคัดน่าจะทันรถทุกคันถึง {0}",
        "moves_until": "ของที่น่าจะไม่ทันรถก่อน {0}",
        "moves_saves": "ทันรถเพิ่ม ก่อน {0}",
        "moves_clear": "เวลาที่{0}ใช้ทำของที่รออยู่",
        "moves_queue": "คิว{0} จาก {1}",
        "moves_only_queue": "คิวสั้นลง แต่ไม่ทำให้ของทันรถเพิ่มก่อน {0}",
        "moves_nobody": "ไม่มีคนทำ",
        "moves_stay": "ถ้าไม่ย้าย",
        "moves_go": "ถ้าย้ายตามนี้",
        "moves_why": "{0}มีของรอนานกว่า แต่ของต้องผ่าน{1}ก่อนขึ้นรถ เติมคนตรงนี้จึงช่วยให้ทันรถมากกว่า",
        "moves_confirm": "ยังไม่ได้สั่งย้าย หัวหน้ากะยืนยันได้บนบอร์ด",
        "moves_now": "คนที่ทำอยู่ตอนนี้",
        "moves_open": "ไปยืนยันบนบอร์ด",
        "people": "{0} คน",
        "pieces": "{0} ชิ้น",
        "queue_here": "ชิ้นในศูนย์ตอนนี้",
        "queue_slowest": "คิวนานสุด: {0}",
        "queue_nobody": "{0}มีของรอ แต่ไม่มีคนทำ",
        "queue_belt": "บนสายพาน",
        "queue_ready": "คัดแล้ว รอขึ้นรถ",
        "queue_ready_means": "รอรถตามรอบของตัวเอง",
        "queue_people": "{0} คนทำอยู่",
        "queue_time": "{0} คน อีกราว {1}",
        "queue_soon": "{0} คน ไม่ถึง 5 นาที",
        "queue_note": "เวลาไม่รวมของที่จะเข้ามาเพิ่ม",
        "help": (
            "ถามได้เลยครับ เช่น\n"
            "• รถไปเชียงใหม่ทันไหม\n"
            "• ทำไมรถไปขอนแก่นช้า\n"
            "• ป้อนสายพานมีกี่คน\n\n"
            "หรือกดเมนูใต้แชตเพื่อดู รถเสี่ยง ควรย้ายใคร คิวตอนนี้ และสรุปกะ\n\n"
            "ศูนย์และตัวเลขในแชตนี้เป็นข้อมูลจำลอง"
        ),
        "hello_group": (
            "สวัสดีครับ ผม sortdesk ช่วยดูรถและคิวในศูนย์คัดแยก\n"
            "แท็กชื่อผมแล้วถามได้เลย หรือพิมพ์ /ช่วย เพื่อดูวิธีใช้\n\n"
            "ศูนย์และตัวเลขเป็นข้อมูลจำลอง"
        ),
        "thanks": "ยินดีครับ มีอะไรให้ดูอีกถามได้เลย",
        "noted": "รับทราบครับ อยากดูอะไรต่อ กดเมนูใต้แชตได้เลย",
        "bye": "แล้วเจอกันครับ ขอให้กะราบรื่น",
        "id": "รหัสของห้องนี้คือ\n{0}",
        "only_text": "ผมอ่านได้เฉพาะข้อความครับ ลองพิมพ์ถาม หรือกดปุ่มข้างล่างได้เลย",
    },
    "en": {
        "at": "{0}",
        "sources": "From {0}",
        "more_trucks": "and {0} more on the board",
        "open": "Open the board",
        "risk_because": "Main reason",
        "risk_label": "leave parcels behind",
        "stopped_label": "wait for the sorter",
        "stopped_alt": "The sorter is stopped. Trucks with parcels to sort ({0}): {1}",
        "stopped_figure": "stopped since {0}",
        "stopped_moves": "Moving people now gets no more parcels onto a truck",
        "stopped_later": "Once it runs again, move",
        "stopped_queue": "The queues will not shrink until it runs",
        "trucks": "{0}",
        "first_cutoff": "first cut-off,",
        "in": "in {0}",
        "risk_alt": "Trucks likely to leave parcels behind ({0}): {1}",
        "late": "{0} late",
        "sorted_by": "done about {0}",
        "unsorted": "{0} of {1} left to sort",
        "stopped": "sorter stopped",
        "full": "full",
        "left": "about {0} will not fit",
        "ask_why": "Why will the {0} truck be late?",
        "who": "Who should move?",
        "calm_title": "Every truck should make its cut-off",
        "calm_free": "No truck to load for now",
        "calm_none": "No truck cuts off in the next 3 hours",
        "done": "sorted",
        "tight": "just in time",
        "ok": "on time",
        "all_sorted": "all {0} sorted",
        "coming": "{0} still to arrive",
        "moves_title": "People to move now: {0}",
        "moves_needed": "people to move",
        "moves_missed": "miss a truck by {0}",
        "moves_none": "Nobody needs to move right now",
        "moves_no_help": "About {0} parcels look likely to miss a truck by {1}, but moving people would not help",
        "moves_on_time": "Waiting parcels should make every truck up to {0}",
        "moves_until": "Parcels likely to miss a truck by {0}",
        "moves_saves": "more make it by {0}",
        "moves_clear": "Time to clear {0}",
        "moves_queue": "queue at {0}, was {1}",
        "moves_only_queue": "The queue gets shorter, but no more parcels make a truck by {0}",
        "moves_nobody": "nobody there",
        "moves_stay": "If nobody moves",
        "moves_go": "With these moves",
        "moves_why": "Parcels wait longer at {0}, but they pass {1} before a truck, so people there save more",
        "moves_confirm": "Nothing has been ordered. The shift lead confirms on the board",
        "moves_now": "People working now",
        "moves_open": "Confirm on the board",
        "people": "{0}",
        "pieces": "{0}",
        "queue_here": "parcels in the hub",
        "queue_slowest": "longest queue: {0}",
        "queue_nobody": "Nobody is working {0}, and parcels wait there",
        "queue_belt": "on the belt",
        "queue_ready": "sorted, waiting to load",
        "queue_ready_means": "each waits for its own truck",
        "queue_people": "{0} people",
        "queue_time": "{0} people, about {1}",
        "queue_soon": "{0} people, under 5 min",
        "queue_note": "Times leave out what is still to come",
        "help": (
            "Just ask, for example:\n"
            "• Will the Chiang Mai truck make it?\n"
            "• Why is the Khon Kaen truck late?\n"
            "• How many people are on induct?\n\n"
            "Or use the menu under the chat: trucks at risk, who to move, queues and the shift so far.\n\n"
            "The hub and the numbers in this chat are simulated data."
        ),
        "hello_group": (
            "Hi, I'm sortdesk. I watch the trucks and queues in the sort centre.\n"
            "Tag me with a question, or send /help.\n\n"
            "The hub and the numbers are simulated data."
        ),
        "thanks": "You're welcome. Ask me anything else.",
        "noted": "Noted. Use the menu under the chat for more.",
        "bye": "See you. Have a smooth shift.",
        "id": "This chat's ID is\n{0}",
        "only_text": "I can only read text. Type a question, or tap a button below.",
    },
}
# what the menu and the quick-reply buttons send, which is also what they show
ASKS: dict[str, dict[Card, str]] = {
    "th": {"risk": "รถเสี่ยง", "moves": "ควรย้ายใคร", "queue": "คิวตอนนี้", "shift": "สรุปกะ"},
    "en": {"risk": "Trucks at risk", "moves": "Who should move?", "queue": "Queues now", "shift": "Shift so far"},
}
# what stands for a card without being a question about it
CARDS: dict[Card, set[str]] = {
    "risk": {"แจ้งเตือน", "เตือน", "alerts", "alert"},
    "moves": set(),
    "queue": set(),
    "shift": {"shift so far", "shift"},
}
CARD_OF: dict[str, Card] = {"risk": "risk", "count": "risk", "moves": "moves", "summary": "shift"}
WHY = re.compile(r"ทำไม|เพราะ|สาเหตุ|เกิดจาก|\bwhy\b")
WHERE_ID = {"id", "ไอดี", "รหัส", "groupid", "userid"}


def card_of(asked: question.Asked, text: str) -> Card | None:
    """The card that answers a question about now and about no truck in particular."""
    if (
        asked.places
        or asked.unknown
        or asked.when
        or asked.shift
        or asked.missed
        or asked.hours
        or asked.clock
        or WHY.search(text.lower())
    ):
        return None
    if asked.topic == "floor":
        return "queue" if not asked.role and re.search(r"คิว|queue", text.lower()) else None
    if asked.topic == "count" and "กี่" in text and not asked.late:
        return None  # the card's large number is the trucks at risk, not how many there are
    return CARD_OF.get(asked.topic)


# the KPI views in words a person on the floor uses
VIEWS = {
    "th": {
        "truck": "ตารางรถ",
        "parcel_progress": "สถานะพัสดุ",
        "staff_on_shift": "คนที่เข้ากะ",
        "planned_staff": "แผนกำลังคน",
        "volume_plan": "แผนปริมาณ",
        "sorter_outage": "บันทึกเครื่องหยุด",
        "inbound_truck": "รถเข้า",
        "confirmed_move": "การย้ายที่ยืนยัน",
    },
    "en": {
        "truck": "the truck schedule",
        "parcel_progress": "parcel scans",
        "staff_on_shift": "who is on shift",
        "planned_staff": "the staffing plan",
        "volume_plan": "the volume plan",
        "sorter_outage": "sorter stops",
        "inbound_truck": "inbound trucks",
        "confirmed_move": "confirmed moves",
    },
}


def _hhmm(value: str | datetime | None) -> str:
    if value is None:
        return "-"
    ts = datetime.fromisoformat(value) if isinstance(value, str) else value
    return ts.strftime("%H:%M")


def _quick(lang: str) -> dict[str, Any]:
    return {"items": [{"type": "action", "action": ui.says(ask)} for ask in ASKS[lang].values()]}


def _text(text: str, lang: str) -> Message:
    return {"type": "text", "text": text[:TEXT_MAX], "quickReply": _quick(lang)}


def _to_board(board_url: str | None, label: str, main: bool = False) -> list[ui.Node]:
    return [ui.button({"type": "uri", "label": label[: ui.LABEL_MAX], "uri": board_url}, main)] if board_url else []


def _picture(name: str, board_url: str | None) -> str | None:
    """LINE fetches pictures over https only, so a card made without such an address has none."""
    if not board_url or not board_url.startswith("https://"):
        return None
    return f"{board_url.rstrip('/')}/{PICTURES.format(name)}"


def _flex(bubble: ui.Node, alt: str, lang: str) -> Message:
    return {"type": "flex", "altText": alt[:ALT_MAX], "contents": bubble, "quickReply": _quick(lang)}


def _at(as_of: str | datetime | None, lang: str) -> str:
    return WORDS[lang]["at"].format(_hhmm(as_of)) if as_of else ""


def _read_from(numbers: list[Number], source: str, lang: str) -> str:
    """The places the answer's numbers were read from, in plain words. The board lists every number."""
    read = [n["source"] for n in numbers] or [source]
    views = dict.fromkeys(v for one in read for v in re.findall(r"kpi\.(\w+)", one))
    return ", ".join(VIEWS[lang][v] for v in views if v in VIEWS[lang])


def answer_message(answer: dict[str, Any], board_url: str | None) -> Message:
    """One card: the answer, then what it was read from."""
    lang = lang_of(answer["question"])
    # a draft for the team waits for the shift lead on the board; LINE only gets the answer
    text = answer["text"]
    body = [ui.text(text[:2000], "md", wrap=True, lineSpacing="5px")]
    if places := _read_from(answer.get("numbers") or [], answer.get("source") or "", lang):
        body += [ui.rule(), ui.small(WORDS[lang]["sources"].format(places))]
    top = ui.head("sortdesk", _at(answer.get("as_of"), lang), ui.GRID)
    return _flex(ui.bubble(top, body, _to_board(board_url, WORDS[lang]["open"])), text, lang)


def at_risk(trips: list[TripRisk]) -> list[TripRisk]:
    """The trucks worth a push message: estimated to miss the cut-off, held up by a stopped sorter, or full."""
    return [t for t in trips if t.get("on_time") in ("late", "stopped", "full")]


STATE = {"late": ui.RED, "stopped": ui.RED, "full": ui.RED, "tight": ui.AMBER, "ok": ui.GREEN, "done": ui.GREEN}


def _until(cutoff: datetime, as_of: datetime, words: Mapping[str, str], lang: str) -> str:
    left = round((cutoff - as_of).total_seconds() / 60)
    return words["in"].format(span(max(0, left), lang))


def _first(trips: list[TripRisk], as_of: datetime, words: Mapping[str, str], lang: str) -> ui.Node:
    """The deadline that comes first, as a figure."""
    cutoff = min(t["cutoff"] for t in trips)
    return ui.figure(_hhmm(cutoff), f"{words['first_cutoff']} {_until(cutoff, as_of, words, lang)}")


def _truck(trip: TripRisk, lang: str, why: list[str] | None = None) -> ui.Node:
    """One truck: when it leaves and for where, how it stands, and what is left to do."""
    words, how, by = WORDS[lang], trip.get("on_time") or "ok", trip.get("sorted_by")
    hub = trip["hub_en"] if lang == "en" else trip["hub_th"]
    state, end = words[how], ""
    if how == "late":
        late = max(1, round((by - trip["cutoff"]).total_seconds() / 60)) if by else 1
        state = state.format(span(late, lang))
        end = words["sorted_by"].format(_hhmm(by.astimezone(BANGKOK))) if by else ""
    if how == "full":
        said = words["left"].format(f"{trip['left_behind']:,}")
    elif trip["waiting_sort"]:
        said = words["unsorted"].format(f"{trip['waiting_sort']:,}", f"{trip['promised']:,}")
    elif trip["not_arrived"]:
        said = words["coming"].format(f"{trip['not_arrived']:,}")
    else:
        said = words["all_sorted"].format(f"{trip['promised']:,}")
    return ui.marked(
        STATE[how],
        ui.row(
            ui.bold(_hhmm(trip["cutoff"]), "md", flex=0),
            ui.bold(hub, "md", flex=1, adjustMode="shrink-to-fit"),
            ui.bold(state, "sm", STATE[how], flex=0, gravity="center"),
            spacing="md",
        ),
        ui.row(ui.small(said, flex=1), *([ui.small(end, flex=0)] if end else []), spacing="sm"),
        *(ui.small(w) for w in why or []),
        action=ui.says(words["ask_why"].format(hub), hub),
    )


def alert_message(
    trips: list[TripRisk],
    as_of: datetime,
    board_url: str | None,
    lang: str = "th",
    moves: list[Move] | None = None,
) -> Message:
    """One card for every truck in `trips`, so a check that finds three trucks costs one message.

    `moves` is what the planner suggests, for a card nobody asked for: it should say what to do too.
    """
    words = WORDS[lang]
    # that it is full is already said
    why = [[cause_words(c, lang) for c in t.get("causes", []) if c["code"] != "truck_full"][:1] for t in trips]
    reasons = [w[0] for w in why if w]
    waiting = [t for t in trips if t.get("on_time") != "full"]
    # one reason for every truck that waits is said once, above the trucks
    shared = 1 < len(waiting) <= len(reasons) and len(set(reasons)) == 1
    more = [words["more_trucks"].format(len(trips) - SHOWN_TRUCKS)] if len(trips) > SHOWN_TRUCKS else []
    names = ", ".join(
        f"{t['hub_en'] if lang == 'en' else t['hub_th']} {_hhmm(t['cutoff'])}" for t in trips[:SHOWN_TRUCKS]
    )
    body: list[ui.Node] = []
    if shared:
        body.append(ui.column(ui.small(words["risk_because"]), ui.bold(reasons[0], wrap=True), spacing="xs"))
    for i, (trip, reason) in enumerate(zip(trips[:SHOWN_TRUCKS], why, strict=False)):
        body += [*([ui.rule()] if i or shared else []), _truck(trip, lang, [] if shared else reason)]
    if more:
        body += [ui.rule(), ui.small(more[0])]
    if moves:
        who = ui.bold(list_moves(moves, lang), wrap=True)
        body += [ui.rule(), ui.column(ui.small(words["who"]), who, spacing="xs")]
    held = all(t.get("on_time") == "stopped" for t in trips)  # nobody knows yet whether they are late
    figures = [
        ui.figure(words["trucks"].format(len(trips)), words["stopped_label" if held else "risk_label"], ui.RED),
        _first(trips, as_of, words, lang),
    ]
    top = ui.head(ASKS[lang]["risk"], _at(as_of, lang), ui.RED, figures, _picture("risk", board_url))
    buttons = [ui.button(ui.says(ASKS[lang]["moves"], words["who"]), main=True), *_to_board(board_url, words["open"])]
    alt = " ".join([words["stopped_alt" if held else "risk_alt"].format(len(trips), names), *more])
    return _flex(ui.bubble(top, body, buttons), alt, lang)


def stop_message(since: datetime, as_of: datetime, waiting: int, board_url: str | None) -> Message:
    """Pushed when the sorter has stopped. Thai only, like the shift report."""
    took = span(round((as_of - since).total_seconds() / 60), "th")
    began = _hhmm(since.astimezone(BANGKOK))
    figures = [
        ui.figure(took, f"หยุดตั้งแต่ {began}", ui.RED),
        ui.figure(f"{waiting} คัน", "ยังรอคัด ใน 3 ชม.นี้"),
    ]
    top = ui.head("เครื่องคัดแยกหยุด", _at(as_of, "th"), ui.RED, figures, _picture("stop", board_url))
    see = ui.button(ui.says(ASKS["th"]["risk"], "ดูรถเสี่ยง"), main=True)
    buttons = [see, *_to_board(board_url, WORDS["th"]["open"])]
    return _flex(ui.bubble(top, [], buttons), f"เครื่องคัดแยกหยุดตั้งแต่ {began} ผ่านมา {took}", "th")


def back_message(
    since: datetime, ended: datetime, as_of: datetime, trips: list[TripRisk], board_url: str | None
) -> Message:
    """Pushed when the sorter runs again after a stop the chat was told about, with the trucks at risk after it."""
    risky = len(trips)
    took = span(round((ended - since).total_seconds() / 60), "th")
    period = f"{_hhmm(since.astimezone(BANGKOK))}–{_hhmm(ended.astimezone(BANGKOK))}"
    figures = [
        ui.figure(f"{risky} คัน", "ไม่ทันรอบ ใน 3 ชม.นี้", ui.RED if risky else ui.GREEN),
        ui.figure(took, f"หยุดไป {period}"),
    ]
    top = ui.head("เครื่องคัดแยกเดินแล้ว", _at(as_of, "th"), ui.GREEN, figures, _picture("queue", board_url))
    body: list[ui.Node] = []
    for trip in trips[:SHOWN_TRUCKS]:
        body += [*([ui.rule()] if body else []), _truck(trip, "th")]
    see = [ui.button(ui.says(ASKS["th"]["risk"], "ดูรถเสี่ยง"), main=True)] if risky else []
    buttons = [*see, *_to_board(board_url, WORDS["th"]["open"])]
    return _flex(ui.bubble(top, body, buttons), f"เครื่องคัดแยกเดินแล้ว หยุดไป {took} ({period})", "th")


def risk_message(trips: list[TripRisk], as_of: datetime, board_url: str | None, lang: str = "th") -> Message:
    """What the menu's first button shows: the trucks at risk, or that there are none and which leave next."""
    late, words = at_risk(trips), WORDS[lang]
    if late:
        return alert_message(late, as_of, board_url, lang)
    title = words["calm_title"] if trips else words["calm_free"]
    body = [ui.bold(title, "md", wrap=True)]
    if not trips:
        body.append(ui.small(words["calm_none"]))
    for trip in sorted(trips, key=lambda t: t["cutoff"])[:SHOWN_NEXT]:
        body += [ui.rule(), _truck(trip, lang)]
    figures = [
        ui.figure(words["trucks"].format(0), words["risk_label"], ui.GREEN),
        *([_first(trips, as_of, words, lang)] if trips else []),
    ]
    top = ui.head(ASKS[lang]["risk"], _at(as_of, lang), ui.GREEN, figures, _picture("calm", board_url))
    return _flex(ui.bubble(top, body, _to_board(board_url, words["open"])), title, lang)


def _versus(stay: float, go: float, said: tuple[str, str], words: Mapping[str, str]) -> list[ui.Node]:
    """With and without the moves, as two bars on one scale. The bar for moving is the shorter one."""
    most = max(stay, go) or 1
    lines = ((words["moves_stay"], stay, said[0], ui.STEPS[1]), (words["moves_go"], go, said[1], ui.GREEN))
    return [
        ui.column(
            ui.row(ui.text(label, "sm", ui.MUTE, flex=1), ui.bold(value, "sm", flex=0)),
            ui.level(amount / most, color),
            spacing="xs",
        )
        for label, amount, value, color in lines
    ]


def moves_message(plan: Plan, floor: Floor, as_of: datetime, board_url: str | None, lang: str = "th") -> Message:
    """Who the planner would move now. Reading only: the shift lead confirms on the board."""
    words, role, until = WORDS[lang], ROLE_IN[lang], _hhmm(plan["until"].astimezone(BANGKOK))
    before, after, moves = plan["missed_before"], plan["missed_after"], plan["moves"]
    if since := floor.get("stopped_since"):
        return _moves_stopped(moves, since, as_of, board_url, lang)
    if not moves:
        figures = [
            ui.figure(words["people"].format(0), words["moves_needed"], ui.GREEN),
            ui.figure(
                words["pieces"].format(f"{before:,}"), words["moves_missed"].format(until), ui.RED if before else ui.INK
            ),
        ]
        top = ui.head(
            ASKS[lang]["moves"],
            _at(as_of, lang),
            ui.RED if before else ui.GREEN,
            figures,
            _picture("moves" if before else "calm", board_url),
        )
        there = [ui.row(ui.text(role[r], "sm", ui.MUTE, flex=1), _people(floor, r, words)) for r in ROLES]
        body = [
            ui.bold(words["moves_none"], "md", wrap=True),
            ui.small(_no_moves(plan, words)),
            ui.rule(),
            ui.small(words["moves_now"]),
            *there,
        ]
        return _flex(ui.bubble(top, body, _to_board(board_url, words["open"])), words["moves_none"], lang)
    people, into = sum(m["people"] for m in moves), {m["to_role"]: m for m in moves}
    figures = [ui.figure(words["people"].format(people), words["moves_needed"])]
    if after < before:
        saved = words["pieces"].format(f"{before - after:,}")
        figures.append(ui.figure(saved, words["moves_saves"].format(until), ui.GREEN))
    elif before == after:
        name, move = next(iter(into.items()))
        was = move["hours_before"]
        stay = words["moves_nobody"] if was is None else span(round(was * 60), lang)
        label = words["moves_queue"].format(role[name], stay)
        figures.append(ui.figure(span(round(move["hours_after"] * 60), lang), label, ui.GREEN))
    body = [
        ui.row(
            ui.bold(f"{role[m['from_role']]} → {role[m['to_role']]}", "md", flex=1, wrap=True),
            ui.bold(words["people"].format(m["people"]), "md", flex=0),
            spacing="md",
        )
        for m in moves
    ]
    if before != after:
        said = (words["pieces"].format(f"{before:,}"), words["pieces"].format(f"{after:,}"))
        body += [ui.rule(), ui.small(words["moves_until"].format(until)), *_versus(before, after, said, words)]
    else:  # no more parcels make their truck, so say what the moves are for
        for name, move in into.items():
            was, will = move["hours_before"], move["hours_after"]
            stay = words["moves_nobody"] if was is None else span(round(was * 60), lang)
            body += [
                ui.rule(),
                ui.small(words["moves_clear"].format(role[name])),
                *_versus(will * 2 if was is None else was, will, (stay, span(round(will * 60), lang)), words),
            ]
        body.append(ui.small(words["moves_only_queue"].format(until)))
    slowest = max(ROLES, key=lambda r: _hours(floor, r))
    # the queue card may show the longest wait where people are taken from, so say why; manual sort is a way
    # around the belt, so the reason holds only from the doors to the belt
    if after < before and slowest == "unload" and {"unload"} <= {m["from_role"] for m in moves}:
        if all(m["to_role"] == "induct" for m in moves):
            body.append(ui.small(words["moves_why"].format(role["unload"], role["induct"])))
    body += [ui.rule(), ui.small(words["moves_confirm"])]
    top = ui.head(ASKS[lang]["moves"], _at(as_of, lang), ui.AMBER, figures, _picture("moves", board_url))
    alt = f"{words['moves_title'].format(people)}: {list_moves(moves, lang)}"
    return _flex(ui.bubble(top, body, _to_board(board_url, words["moves_open"], main=True)), alt, lang)


def _stopped_for(since: datetime, as_of: datetime, words: Mapping[str, str], lang: str) -> ui.Node:
    took = span(max(0, round((as_of - since).total_seconds() / 60)), lang)
    return ui.figure(took, words["stopped_figure"].format(_hhmm(since.astimezone(BANGKOK))), ui.RED)


def _moves_stopped(moves: list[Move], since: datetime, as_of: datetime, board_url: str | None, lang: str) -> Message:
    """While the sorter is stopped nobody can say what a move saves, so the card says that and no figure."""
    words, told = WORDS[lang], stopped_words(since, as_of, lang)
    told = told[0].upper() + told[1:]
    body = [ui.bold(told, "md", wrap=True), ui.small(words["stopped_moves"])]
    if moves:
        later = ui.bold(list_moves(moves, lang), wrap=True)
        body += [ui.rule(), ui.column(ui.small(words["stopped_later"]), later, spacing="xs")]
    figures = [_stopped_for(since, as_of, words, lang)]
    top = ui.head(ASKS[lang]["moves"], _at(as_of, lang), ui.RED, figures, _picture("stop", board_url))
    return _flex(ui.bubble(top, body, _to_board(board_url, words["open"])), told, lang)


def _people(floor: Floor, role: str, words: Mapping[str, str]) -> ui.Node:
    return ui.bold(words["people"].format(floor["heads"].get(role, 0)), "sm", flex=0)


def _hours(floor: Floor, role: str) -> float:
    return hours_at(role, floor["queues"].get(role, 0), floor["heads"], floor.get("look"))


def _so_long(hours: float, lang: str) -> str:
    """To the nearest five minutes: "0.9 hours" is not how a shift lead tells time."""
    return span(round(hours * 12) * 5, lang)


def _no_moves(plan: Plan, words: Mapping[str, str]) -> str:
    """Why nobody needs to move: every truck is made, or moving people would not help."""
    until = _hhmm(plan["until"].astimezone(BANGKOK))
    if plan["missed_before"]:
        return words["moves_no_help"].format(f"{plan['missed_before']:,}", until)
    return words["moves_on_time"].format(until)


def _stage(name: str, pieces: str, color: str, under: str = "", under_color: str = ui.MUTE) -> ui.Node:
    """One place in the hub: its colour in the bar, its name, how many parcels, and one line about it."""
    return ui.marked(
        color,
        ui.row(ui.text(name, "sm", flex=1, wrap=True), ui.bold(pieces, "sm", flex=0), spacing="md"),
        *([ui.small(under, under_color)] if under else []),
    )


def queue_message(
    floor: Floor, waits: Waiting, plan: Plan, as_of: datetime, board_url: str | None, lang: str = "th"
) -> Message:
    """Every parcel in the hub by where it is now, so the rows add up to the shift card's total.

    A long queue is not a reason to move people when every truck is still made, so whether the card
    points to the moves is the planner's answer, the same one the moves card gives.
    """
    words, role, queues = WORDS[lang], ROLE_IN[lang], floor["queues"]
    hours = {r: _hours(floor, r) for r in ROLES}
    empty = [r for r in ROLES if hours[r] == float("inf")]
    on_belt = max(0, waits["to_sort"] - sum(queues.values()))
    color = dict(zip(("unload", "induct", "belt", "ready"), ui.STEPS, strict=True)) | {"manual_sort": ui.STEPS[1]}
    note: list[ui.Node] = []
    since = floor.get("stopped_since")
    if since:
        note = [
            ui.text(stopped_words(since, as_of, lang), "sm", ui.RED, wrap=True),
            ui.small(words["stopped_queue"]),
        ]
        hours = dict.fromkeys(ROLES, 0.0)  # how long a queue takes is not known until it runs
    elif empty:
        note = [ui.text(words["queue_nobody"].format(role[empty[0]]), "sm", ui.RED, wrap=True)]
    elif not plan["moves"]:
        note = [ui.small(_no_moves(plan, words))]
    rows: list[ui.Node] = []
    for r in ROLES:
        heads = floor["heads"].get(r, 0)
        said = words["queue_people"].format(heads)
        if 0 < hours[r] < 1 / 12:
            said = words["queue_soon"].format(heads)
        elif 0 < hours[r] < float("inf"):
            said = words["queue_time"].format(heads, _so_long(hours[r], lang))
        n = words["pieces"].format(f"{queues.get(r, 0):,}")
        rows.append(_stage(role[r], n, color[r], said, ui.RED if r in empty else ui.MUTE))
        if r == "induct" and on_belt:
            rows.append(_stage(words["queue_belt"], words["pieces"].format(f"{on_belt:,}"), color["belt"]))
    ready = words["pieces"].format(f"{waits['to_load']:,}")
    rows.append(_stage(words["queue_ready"], ready, color["ready"], words["queue_ready_means"]))
    parts = [
        (queues.get("unload", 0), color["unload"]),
        (queues.get("induct", 0) + queues.get("manual_sort", 0), color["induct"]),
        (on_belt, color["belt"]),
        (waits["to_load"], color["ready"]),
    ]
    body = [*note, ui.bar(parts, 12), *rows]
    if any(0 < h < float("inf") for h in hours.values()):
        body.append(ui.small(words["queue_note"]))
    buttons = [
        *([ui.button(ui.says(ASKS[lang]["moves"], words["who"]), main=True)] if plan["moves"] and not since else []),
        *_to_board(board_url, words["open"]),
    ]
    total = f"{sum(n for n, _ in parts):,}"
    figures = [ui.figure(total, words["queue_here"])]
    timed = {r: h for r, h in hours.items() if 1 / 12 <= h < float("inf")}
    if since:
        figures.append(_stopped_for(since, as_of, words, lang))
    elif empty:
        figures.append(ui.figure(words["people"].format(0), role[empty[0]], ui.RED))
    elif timed:
        slowest = max(timed, key=lambda r: timed[r])
        figures.append(ui.figure(_so_long(timed[slowest], lang), words["queue_slowest"].format(role[slowest])))
    state = ui.RED if empty or since else ui.AMBER if plan["moves"] else ui.GREEN
    top = ui.head(ASKS[lang]["queue"], _at(as_of, lang), state, figures, _picture("queue", board_url))
    alt = ", ".join(f"{role[r]} {queues.get(r, 0):,}" for r in ROLES)
    return _flex(ui.bubble(top, body, buttons), f"{ASKS[lang]['queue']}: {alt}", lang)


def confirmed_message(message: str, approved_at: datetime, own_data: bool = False) -> Message:
    """A message exactly as the lead confirmed it on the board, with when that was."""
    at = _hhmm(approved_at.astimezone(BANGKOK))
    # the simulated hub says so under the message; a hub's own records are not simulated
    simulated = "" if own_data else " · ข้อมูลจำลอง"
    return {"type": "text", "text": f"{message}\n\nหัวหน้ากะยืนยันเมื่อ {at} น.{simulated}"[:TEXT_MAX]}


class RightNow(TypedDict):
    """What only matters while the shift is still running."""

    to_sort: int  # of the parcels in the hub, not sorted yet
    stopped: NotRequired[bool]  # the sorter, so the trucks only wait for it
    at_risk: int  # trucks in the next three hours that look likely to miss their cut-off


def report_message(report: Summary, board_url: str | None, right_now: RightNow | None = None) -> Message:
    """The shift so far, or the whole shift once it has ended, as one card. Thai only, like the summary behind it."""
    as_of = report["as_of"].astimezone(BANGKOK)
    start = _hhmm(report["shift_start"].astimezone(BANGKOK))
    ended = as_of >= report["shift_end"].astimezone(BANGKOK)
    period = f"{start}–{_hhmm(report['shift_end'].astimezone(BANGKOK))}"
    title = f"สรุปกะ {period}" if ended else f"กะ {period} ถึงตอนนี้"
    late, gone, came = report["late_trucks"], report["dispatched"], report["received"]
    # what was here when the shift began, counted back so that the numbers below add up
    before = report["backlog"] + gone - came
    flow: list[ui.Node] = []
    if came or gone or ended:
        flow = [
            *([_line("ค้างมาก่อนกะ", f"{before:,} ชิ้น")] if before > 0 else []),
            _line("เข้ามาในกะนี้", f"+{came:,} ชิ้น" if came else "0 ชิ้น"),
            _line("ออกไปกับรถ", f"−{gone:,} ชิ้น" if gone else "0 ชิ้น"),
        ]
    else:  # the first minutes of a shift: three lines would only say the total above again
        flow = [ui.small(f"ตั้งแต่ {start} ยังไม่มีของเข้าหรือออก")]
    hub: list[ui.Node] = []
    if right_now:
        on_trucks = report["queues"]["unload"]
        parts = [
            ("บนรถเข้า รอขนลง", on_trucks, ui.STEPS[0]),
            ("ขนลงแล้ว รอคัด", max(0, right_now["to_sort"] - on_trucks), ui.STEPS[1]),
            ("คัดแล้ว รอขึ้นรถ", max(0, report["backlog"] - right_now["to_sort"]), ui.STEPS[3]),
        ]
        hub = [ui.rule(), ui.bar([(n, color) for _, n, color in parts], 12)]
        hub += [_stage(name, f"{n:,} ชิ้น", color) for name, n, color in parts]
    checks = [_check("รถที่ออกช้ากว่าแผน", f"{len(late)} เที่ยว" if late else "ไม่มี", ui.AMBER if late else ui.GREEN)]
    if report["full_trucks"]:
        checks.append(_check("รถเต็ม ของขึ้นไม่หมด", f"{len(report['full_trucks'])} เที่ยว", ui.AMBER))
    if report["staffing_gaps"]:
        # who was moved in since is the next row's to say
        gaps = [gap.split(" (")[0].removesuffix(" คน") for gap in report["staffing_gaps"]]
        one = len(gaps) == 1  # a single stage fits beside the label
        checks.append(_check("คนมาไม่ครบ", gaps[0] if one else "", ui.AMBER, "" if one else " · ".join(gaps)))
    if report["moves"]:
        checks.append(_check("ย้ายคนไปแล้ว", "", ui.GREEN, under=list_moves(report["moves"], "th")))
    body = [*flow, *hub, ui.rule(), *checks]
    # trucks without a known cause share one block, so the card says that once
    unknown: list[ui.Node] = []
    for truck in late[:SHOWN_TRUCKS]:
        late_by = ui.bold(f"รถไป{truck['destination']} ช้า {truck['late_minutes']} นาที", wrap=True)
        if truck["causes"]:
            why = "; ".join(c["text"] for c in truck["causes"])
            body += [ui.rule(), ui.column(late_by, ui.small(why), spacing="xs")]
        else:
            unknown.append(late_by)
    if unknown:
        body += [ui.rule(), ui.column(*unknown, ui.small("ข้อมูลที่มีไม่ได้บอกสาเหตุ"), spacing="xs")]
    if len(late) > SHOWN_TRUCKS:
        body.append(ui.small(WORDS["th"]["more_trucks"].format(len(late) - SHOWN_TRUCKS)))
    alt = f"{title}: เข้า {came:,} ออก {gone:,} ค้าง {report['backlog']:,} ชิ้น รถออกช้า {len(late)} เที่ยว"
    see = [ui.button(ui.says(ASKS["th"]["risk"], "ดูรถเสี่ยง"), main=True)] if right_now and right_now["at_risk"] else []
    risky = right_now["at_risk"] if right_now else 0
    if right_now:
        label = "รอเครื่องคัดแยก" if right_now.get("stopped") and risky else "ไม่ทันรอบ ใน 3 ชม.นี้"
        first = ui.figure(f"{risky} คัน", label, ui.RED if risky else ui.GREEN)
    else:
        first = ui.figure(f"{len(late)} เที่ยว", "ออกช้ากว่าแผน", ui.AMBER if late else ui.GREEN)
    figures = [first, ui.figure(f"{report['backlog']:,}", "ชิ้นในศูนย์" if ended else "ชิ้นในศูนย์ตอนนี้")]
    state = ui.RED if risky else ui.AMBER if late or report["full_trucks"] or report["staffing_gaps"] else ui.GREEN
    name = ("จบ" if ended else "") + f"{SHIFTS.get(start, 'กะ')} {period}"
    top = ui.head(name, _at(as_of, "th"), state, figures, _picture("shift", board_url))
    return _flex(ui.bubble(top, body, [*see, *_to_board(board_url, WORDS["th"]["open"])]), alt, "th")


def _line(label: str, value: str) -> ui.Node:
    return ui.row(ui.text(label, "sm", ui.MUTE, flex=1), ui.bold(value, "sm", flex=0), spacing="md")


def _check(label: str, value: str, color: str, under: str = "") -> ui.Node:
    """One thing a lead checks at handover, with a stripe that says whether it needs a look."""
    return ui.marked(color, _line(label, value or " "), *([ui.bold(under, "sm", wrap=True)] if under else []))


def _mentioned(message: dict[str, Any]) -> bool:
    return any(m.get("isSelf") for m in (message.get("mention") or {}).get("mentionees", []))


def _without_mentions(message: dict[str, Any]) -> str:
    """The text with every @mention cut out, so "@sortdesk รถคันไหนเสี่ยง" asks "รถคันไหนเสี่ยง"."""
    text: str = message.get("text", "")
    for m in sorted((message.get("mention") or {}).get("mentionees", []), key=lambda m: -m.get("index", 0)):
        start, length = m.get("index", 0), m.get("length", 0)
        text = text[:start] + text[start + length :]
    return text.strip()


def _among(text: str, known: Mapping[K, set[str]]) -> K | None:
    word = text.strip().lstrip("/").strip().rstrip("?!. ").lower()
    return next((name for name, words in known.items() if word in words), None)


def chat_id(source: dict[str, Any]) -> str:
    """Where a push to this chat goes: the group, the room, or the user."""
    return str(source.get("groupId") or source.get("roomId") or source.get("userId") or "")


def _said(lang: str, key: str, own_data: bool | Callable[[], bool]) -> str:
    """A small-talk reply. The help text and the group greeting end with a paragraph calling the hub
    and its numbers simulated data; when a hub's own files are loaded that paragraph goes, and the
    rest reads as it does on the simulated hub. `own_data` may be a callable, asked only here, so
    events the bot stays quiet for never have to look it up."""
    text = WORDS[lang][key]
    if key in ("help", "hello_group") and (own_data() if callable(own_data) else own_data):
        return text.rsplit("\n\n", 1)[0]
    return text


def messages_for(
    event: dict[str, Any],
    ask: Asker,
    cards: Cards,
    board_url: str | None,
    read: Callable[[str, str], question.Asked] = lambda text, who: question.read(text),
    own_data: bool | Callable[[], bool] = False,
) -> list[Message]:
    """What to reply to one LINE event; an empty list means stay quiet.

    `read(text, who)` says what a text asks, with the center's own destinations and what `who` asked before.
    `own_data` says whether a hub's own files are loaded, so the help text and the group greeting do
    not call its numbers simulated. In a group the bot answers only when it is tagged or the message
    starts with "/", so it does not reply to every message the team sends each other.
    """
    source = event.get("source") or {}
    in_group = source.get("type") in ("group", "room")
    kind = event.get("type")
    # a new friend gets the greeting set in LINE Official Account Manager: LINE sends that one itself, so it
    # comes at once even while a free server is still waking up
    if kind == "join":
        return [_text(_said("th", "hello_group", own_data), "th")]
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
    lang = lang_of(text) if text else "th"
    if card := _among(text, CARDS):
        return [cards(card, lang)]
    if _among(text, {"id": WHERE_ID}):
        return [_text(WORDS[lang]["id"].format(chat_id(source)), lang)]
    who = f"line:{source.get('userId') or chat_id(source)}"
    asked = read(text[:500], who)
    if asked.topic in question.SMALL_TALK:
        said = {"thanks": "thanks", "ok": "noted", "bye": "bye"}.get(asked.topic, "help")
        return [_text(_said(lang, said, own_data), lang)]
    if card := card_of(asked, text):
        return [cards(card, lang)]
    return [answer_message(ask(text[:500], who), board_url)]
