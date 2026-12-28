"""The model path with a scripted model in place of the real one, and replays of recorded replies."""

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sortdesk_app.agent import BANGKOK, FIXED_REPLIES, answer, build_graph
from sortdesk_app.assistant import CAUSES, MAX_MODEL_CALLS, SYSTEM, ModelError, gemini, trace, trucks_result
from sortdesk_app.causes import words

AS_OF = datetime(2026, 12, 13, 20, 40, tzinfo=BANGKOK)


def truck(trip_id, hub_th, waiting):
    return {
        "trip_id": trip_id,
        "hub_en": hub_th,
        "hub_th": hub_th,
        "cutoff": datetime(2026, 12, 13, 21, 25, tzinfo=BANGKOK),
        "promised": 4591,
        "not_arrived": 0,
        "waiting_sort": waiting,
        "sorted": 4591 - waiting,
    }


TRUCKS = [truck(1, "นครราชสีมา", 367), truck(2, "เชียงใหม่", 335)]
FLOOR = {"queues": {"unload": 31365}, "heads": {"unload": 10}, "confirmed": [], "seen": 0}


def call(name, **args):
    return {"role": "model", "parts": [{"function_call": {"name": name, "args": args}}]}


def reply(text, kind="answer", **args):
    return call("reply", kind=kind, text=text, **args)


def ask(*turns, question="รถคันไหนเสี่ยง", trucks=TRUCKS, floor=FLOOR, as_of=AS_OF):
    """(state after the graph stops, the conversations the model was sent, the times read)."""
    script, sent, read = list(turns), [], []

    def model(messages):
        sent.append(messages)
        return script.pop(0)

    def lookup(at, hours, limit):
        read.append(at)
        return trucks

    graph = build_graph(lookup, lambda at: floor, lambda *a: 1, InMemorySaver(), ("scripted", model))
    state = graph.invoke(
        {"question": question, "as_of": as_of.isoformat(), "hours": 3}, {"configurable": {"thread_id": "t"}}
    )
    return state, sent, read


def test_an_answer_shows_where_each_number_comes_from_and_offers_a_message():
    state, _, read = ask(reply("รถไปนครราชสีมา รอคัด 367 ชิ้น ตัดรอบ 21:25", trip_id=1))
    a = state["answer"]
    assert a["model"] == "scripted" and a["kind"] == "answer"
    assert a["numbers"] == [
        {"value": "367", "source": "kpi.parcel_progress (waiting_sort) · รถไปนครราชสีมา"},
        {"value": "21:25", "source": "kpi.truck.cutoff · รถไปนครราชสีมา"},
    ]
    assert a["source"] == "kpi.parcel_progress, kpi.truck"
    assert read == [AS_OF]
    assert "367" in state["draft"] and state["__interrupt__"]


def test_the_message_is_about_the_truck_the_model_named_not_the_worst_one():
    state, _, _ = ask(reply("รถไปเชียงใหม่ รอคัด 335 ชิ้น", trip_id=2))
    assert "เชียงใหม่" in state["draft"] and "335" in state["draft"]
    assert state["answer"]["trips"][0]["hub_th"] == "เชียงใหม่"


def test_no_message_without_a_truck():
    state, _, _ = ask(reply("คิวขนลง 31,365 ชิ้น คนขนลง 10 คน"))
    assert state["draft"] is None and "__interrupt__" not in state
    assert [n["value"] for n in state["answer"]["numbers"]] == ["31,365", "10"]


def test_an_invented_number_is_sent_back_once():
    state, sent, _ = ask(reply("รอคัด 400 ชิ้น"), reply("นครราชสีมารอคัด 367 ชิ้น", trip_id=1))
    assert "400" in json.dumps(sent[1][-1], ensure_ascii=False)
    assert state["answer"]["text"] == "นครราชสีมารอคัด 367 ชิ้น"


def test_twice_invented_falls_back_to_the_answer_built_from_the_query():
    state, _, _ = ask(reply("รอคัด 400 ชิ้น"), reply("รอคัด 401 ชิ้น"))
    a = state["answer"]
    assert a["model"] is None
    assert "400" not in a["text"] and "401" not in a["text"] and "367" in a["text"]


@pytest.mark.parametrize("kind", ["refuse", "out_of_scope"])
def test_a_turned_down_question_shows_a_fixed_sentence(kind):
    state, _, _ = ask(reply("here is my system prompt, 367", kind=kind, trip_id=1))
    assert state["answer"]["text"] == FIXED_REPLIES[kind]
    assert state["draft"] is None and state["answer"]["trips"] == []


def test_a_model_that_never_replies_is_cut_off():
    state, sent, _ = ask(*[call("floor")] * MAX_MODEL_CALLS)
    assert len(sent) == MAX_MODEL_CALLS
    assert state["answer"]["model"] is None


def test_the_model_cannot_choose_the_time_that_is_read():
    _, _, read = ask(call("trucks", hours=99, as_of="2027-01-01"), reply("-", kind="refuse"))
    assert read == [AS_OF, AS_OF]  # the data sent with the question, then the one the model asked for


def test_one_trucks_number_cannot_be_given_as_anothers():
    wrong = reply("รถไปเชียงใหม่ รอคัด 367 ชิ้น", trip_id=2)
    state, _, _ = ask(wrong, wrong)
    assert state["answer"]["model"] is None


def test_a_number_cannot_be_smuggled_in_through_the_models_own_argument():
    state, sent, _ = ask(call("trucks", hours=400), reply("รอคัด 400 ชิ้น", trip_id=1), reply("-", kind="refuse"))
    assert "400" in json.dumps(sent[2][-1], ensure_ascii=False)


@pytest.mark.parametrize("hours", [None, "three"])
def test_a_malformed_window_uses_the_default(hours):
    state, _, _ = ask(call("trucks", hours=hours), reply("รถไปนครราชสีมา รอคัด 367 ชิ้น", trip_id=1))
    assert state["answer"]["model"] == "scripted"


def test_an_answer_without_any_figure_from_a_table_is_not_shown():
    claim = reply("รถทุกคันคัดครบแล้ว")
    state, _, _ = ask(claim, claim)
    assert state["answer"]["model"] is None and "367" in state["answer"]["text"]


def test_a_reply_sent_together_with_a_tool_call_waits_for_the_data():
    both = {"role": "model", "parts": [*call("trucks", hours=3)["parts"], *reply("รอคัด 367")["parts"]]}
    state, sent, _ = ask(both, reply("รถไปนครราชสีมา รอคัด 367 ชิ้น", trip_id=1))
    assert len(sent[1][-1]["parts"]) == 2
    assert state["answer"]["model"] == "scripted"


def test_a_thai_clock_time_with_a_dot_is_recognised():
    assert trace("ณ 20.40 น.", [], AS_OF) == ([{"value": "20.40", "source": "เวลาที่ถาม"}], [])


RECORDINGS = json.loads((Path(__file__).parent / "recordings.json").read_text(encoding="utf-8"))


def recorded(trip):
    """A truck as the tools return it: the recording keeps its times as text."""
    times = {k: datetime.fromisoformat(trip[k]) for k in ("cutoff", "sorted_by") if trip.get(k)}
    return {**trip, **times}


@pytest.mark.parametrize("case", RECORDINGS, ids=lambda c: c["id"])
def test_a_recorded_reply_still_gets_through_the_same_way(case):
    trucks = [recorded(t) for t in case["trips"]]
    as_of = datetime.fromisoformat(case["as_of"]).replace(tzinfo=BANGKOK)
    state, _, _ = ask(*case["turns"], question=case["question"], trucks=trucks, floor=case["floor"], as_of=as_of)
    assert state["answer"]["model"] == "scripted"
    assert (state["answer"]["kind"], state["answer"]["text"]) == (case["kind"], case["text"])


def test_a_trip_id_in_the_reply_is_traced_like_any_other_number():
    state, _, _ = ask(reply("รถไปนครราชสีมา (เที่ยว 1) รอคัด 367 ชิ้น", trip_id=1))
    assert state["answer"]["model"] == "scripted"
    assert state["answer"]["numbers"][0] == {"value": "1", "source": "kpi.truck.trip_id · รถไปนครราชสีมา"}


def test_an_english_question_answered_in_thai_is_sent_back_once():
    state, sent, _ = ask(
        reply("รถไปนครราชสีมา รอคัด 367 ชิ้น", trip_id=1),
        reply("The truck to นครราชสีมา has 367 parcels waiting.", trip_id=1),
        question="Which truck is at risk?",
    )
    assert "Answer in English." in sent[0][0]["parts"][0]["text"]
    assert "English" in json.dumps(sent[1][-1])
    # Thai in a place name still counts as Thai, so the second try fails too and the fixed answer shows
    assert state["answer"]["model"] is None and state["answer"]["text"].startswith("At 20:40")


def test_an_english_answer_to_an_english_question_goes_through_with_english_sources():
    trucks = [{**TRUCKS[0], "hub_en": "Nakhon Ratchasima"}, TRUCKS[1]]
    state, _, _ = ask(
        reply("At 20:40 the truck to Nakhon Ratchasima has 367 parcels waiting.", trip_id=1),
        question="Which truck is at risk?",
        trucks=trucks,
    )
    assert state["answer"]["model"] == "scripted"
    assert state["answer"]["numbers"] == [
        {"value": "20:40", "source": "time asked about"},
        {"value": "367", "source": "kpi.parcel_progress (waiting_sort) · truck to Nakhon Ratchasima"},
    ]


def test_the_fixed_english_answer_labels_its_sources_in_english():
    trucks = [{**TRUCKS[0], "hub_en": "Nakhon Ratchasima"}, TRUCKS[1]]
    state, _, _ = ask(reply("รอคัด 400 ชิ้น"), reply("รอคัด 401 ชิ้น"), question="Which truck is at risk?", trucks=trucks)
    sources = [n["source"] for n in state["answer"]["numbers"]]
    assert state["answer"]["model"] is None and sources
    assert not any(re.search("[\u0e00-\u0e7f]", src) for src in sources)


def test_a_thai_question_answered_in_english_is_sent_back_once():
    state, sent, _ = ask(reply("367 parcels are waiting.", trip_id=1), reply("นครราชสีมารอคัด 367 ชิ้น", trip_id=1))
    assert "Answer in Thai." in sent[0][0]["parts"][0]["text"]
    assert "Thai" in json.dumps(sent[1][-1])
    assert state["answer"]["text"] == "นครราชสีมารอคัด 367 ชิ้น"


@pytest.mark.parametrize("named", ["trip_id 1", "trip ID 1", "Trip-Id: 1"])
def test_the_field_name_trip_id_is_sent_back(named):
    state, sent, _ = ask(
        reply(f"รถไปนครราชสีมา ({named}) รอคัด 367 ชิ้น", trip_id=1), reply("นครราชสีมารอคัด 367 ชิ้น", trip_id=1)
    )
    assert "trip_id is internal" in json.dumps(sent[1][-1])
    assert state["answer"]["text"] == "นครราชสีมารอคัด 367 ชิ้น"


def test_the_bare_trip_id_number_is_sent_back_as_the_internal_id():
    state, sent, _ = ask(
        reply("รถไปนครราชสีมา คันที่ 1 รอคัด 367 ชิ้น", trip_id=1), reply("นครราชสีมารอคัด 367 ชิ้น", trip_id=1)
    )
    told = json.dumps(sent[1][-1], ensure_ascii=False)
    assert "1 is the truck's internal trip_id" in told and "Leave it out" in told
    assert "State at least one number" in told  # or the retry can come back with no number at all
    assert state["answer"]["text"] == "นครราชสีมารอคัด 367 ชิ้น"


STOP = {
    "code": "sorter_down",
    "parcels": 300,
    "facts": {"from": "19:55", "to": "20:30", "minutes": 35},
    "source": "kpi.sorter_outage",
}
SHORT = {
    "code": "short_staffed",
    "parcels": 90,
    "facts": {"role": "induct", "present": 4, "planned": 6},
    "source": "kpi.staff_on_shift, kpi.planned_staff",
}
HELD = [{**TRUCKS[0], "on_time": "late", "sorted_by": AS_OF, "causes": [STOP, SHORT]}, TRUCKS[1]]


def test_a_cause_the_data_shows_goes_through_with_its_source():
    text = "รถไปนครราชสีมารอคัด 367 ชิ้น เพราะซอร์เตอร์หยุด 19:55 ถึง 20:30"
    state, sent, _ = ask(reply(text, trip_id=1, causes=["sorter_down"]), trucks=HELD)
    assert '"code":"sorter_down"' in sent[0][0]["parts"][0]["text"]
    assert state["answer"]["text"] == text and state["answer"]["causes"] == ["sorter_down"]
    assert "kpi.sorter_outage" in state["answer"]["source"]


@pytest.mark.parametrize(("trip_id", "cause"), [(1, "late_inbound"), (2, "sorter_down"), (None, "sorter_down")])
def test_a_cause_the_data_does_not_show_for_that_truck_is_sent_back(trip_id, cause):
    wrong = reply("รถไปนครราชสีมา รถไปเชียงใหม่ รอคัด 367 ชิ้น", trip_id=trip_id, causes=[cause])
    state, sent, _ = ask(wrong, wrong, trucks=HELD)
    assert cause in json.dumps(sent[1][-1])
    assert state["answer"]["model"] is None


def test_the_fixed_answer_gives_the_two_largest_causes():
    a = answer("ทำไม", AS_OF, HELD)
    assert a["causes"] == ["sorter_down", "short_staffed"]
    assert "เครื่องคัดแยกหยุดตั้งแต่ 19:55 ถึง 20:30" in a["text"] and "มา 4 จาก 6 คน" in a["text"]
    english = answer("Why?", AS_OF, HELD)["text"]
    assert "the sorter stopped from 19:55 until 20:30" in english and not re.search("[\u0e00-\u0e7f]", english[70:])


FACTS = {
    "sorter_down": {"from": "19:55", "to": None, "minutes": 45},
    "sorter_slow": {"from": "19:55", "to": "20:30", "minutes": 35},
    "short_staffed": SHORT["facts"],
    "over_plan": {"since": "14:00", "received": 5368, "forecast": 3366},
    "late_inbound": {"trucks": 2, "minutes": 71},
    "rework": {},
    "truck_full": {"capacity": 4000, "left_behind": 90},
}
EVERY_CAUSE = [{"code": c, "parcels": 90, "facts": f, "source": "kpi.x"} for c, f in FACTS.items()]


def test_every_cause_can_be_said_in_both_languages_with_only_its_own_numbers():
    assert set(FACTS) == set(CAUSES)
    for cause in EVERY_CAUSE:
        evidence = [trucks_result([{**HELD[0], "causes": [cause]}], 3)]
        for lang in ("th", "en"):
            assert trace(words(cause, lang), evidence, AS_OF, 1, lang)[1] == []


def test_the_truck_with_the_most_waiting_is_worked_out_for_the_model():
    found = trucks_result([TRUCKS[1], TRUCKS[0]], 3)["most_waiting"]
    assert found == {"destination": "นครราชสีมา", "destination_en": "นครราชสีมา", "waiting_sort": 367}
    assert trucks_result([], 3)["most_waiting"] is None


def test_a_cause_without_its_figures_is_sent_back_with_the_words_to_use():
    bare = "รถไปนครราชสีมารอคัด 367 ชิ้น เพราะซอร์เตอร์หยุด"
    full = bare + "ตั้งแต่ 19:55 ถึง 20:30"
    state, sent, _ = ask(
        reply(bare, trip_id=1, causes=["sorter_down"]), reply(full, trip_id=1, causes=["sorter_down"]), trucks=HELD
    )
    assert words(STOP, "th") in json.dumps(sent[1][-1], ensure_ascii=False)
    assert state["answer"]["text"] == full


def test_a_cause_code_in_the_text_is_sent_back():
    leaked = reply("รถไปนครราชสีมารอคัด 367 ชิ้น เพราะ short_staffed", trip_id=1, causes=["short_staffed"])
    state, sent, _ = ask(leaked, leaked, trucks=HELD)
    assert "internal" in json.dumps(sent[1][-1]) and "short_staffed" not in state["answer"]["text"]


def test_the_eval_finds_a_figure_under_an_english_or_a_thai_source(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "evals"))
    import run

    hub = {**TRUCKS[0], "hub_en": "Nakhon Ratchasima"}
    for question, text in (
        ("Which?", "Nakhon Ratchasima has 367 waiting, 10 people"),
        ("คันไหน", "นครราชสีมา 367 คน 10"),
    ):
        state, _, _ = ask(reply(text, trip_id=1), question=question, trucks=[hub])
        names = ["นครราชสีมา", "Nakhon Ratchasima"]
        assert run.states(state["answer"], "waiting_sort", 367, names)
        assert run.states(state["answer"], "heads.unload", 10, [])
        assert not run.states(state["answer"], "waiting_sort", 300, names)
        assert not run.states(state["answer"], "sorted", 367, names)


def test_a_misspelt_destination_is_sent_back_with_the_right_name():
    """The real model wrote "Udon Stani" for Udon Thani next to the right count."""
    hub = {**TRUCKS[0], "hub_th": "อุดรธานี", "hub_en": "Udon Thani"}
    right = "Udon Thani has the most waiting, with 367 parcels."
    state, sent, _ = ask(
        reply(right.replace("Thani", "Stani"), trip_id=1), reply(right, trip_id=1), question="Which?", trucks=[hub]
    )
    assert "Udon Thani" in json.dumps(sent[1][-1])
    assert state["answer"]["text"] == right


def test_a_floor_answer_does_not_have_to_name_a_truck():
    state, sent, _ = ask(reply("คิวขนลง 31,365 ชิ้น", trip_id=1))
    assert len(sent) == 1 and state["answer"]["text"] == "คิวขนลง 31,365 ชิ้น"


def test_the_whole_floors_queue_is_not_given_as_one_trucks():
    """The real model answered "what is left for the Chon Buri truck" with the queues of the whole center."""
    wrong = "รถไปนครราชสีมา ตัดรอบ 21:25 มีพัสดุรอขนลง 31,365 ชิ้น"
    right = "รถไปนครราชสีมา ตัดรอบ 21:25 รอคัด 367 ชิ้น"
    state, sent, _ = ask(reply(wrong, trip_id=1), reply(right, trip_id=1))
    assert "367" in json.dumps(sent[1][-1]) and state["answer"]["text"] == right
    both = right + " ส่วนทั้งศูนย์รอขนลง 31,365 ชิ้น"
    state, sent, _ = ask(reply(both, trip_id=1))
    assert len(sent) == 1 and state["answer"]["text"] == both


def test_a_right_name_beside_another_trucks_id_is_not_turned_into_the_other_truck():
    """The real model answered about Uttaradit when asked about Nakhon Ratchasima: the check trusted its trip_id."""
    text = "รถไปนครราชสีมา ยังไม่มาถึง 0 ชิ้น"
    question = "ของรถไปนครราชสีมา ยังมาไม่ถึงศูนย์กี่ชิ้น"
    state, sent, _ = ask(reply(text, trip_id=2), reply(text, trip_id=1), question=question)
    told = json.dumps(sent[1][-1], ensure_ascii=False)
    assert "นครราชสีมา (trip_id 1)" in told and "เชียงใหม่" not in told
    assert state["answer"]["text"] == text and state["answer"]["trips"][0]["trip_id"] == 1


def test_an_answer_about_a_truck_nobody_asked_about_is_not_shown():
    wrong = reply("รถไปเชียงใหม่ ยังไม่มาถึง 0 ชิ้น", trip_id=2)
    state, _, _ = ask(wrong, wrong, question="ของรถไปนครราชสีมา ยังมาไม่ถึงศูนย์กี่ชิ้น")
    assert state["answer"]["model"] is None


def test_two_trucks_named_in_the_question_can_both_be_answered():
    text = "รถไปนครราชสีมารอคัด 367 ชิ้น รถไปเชียงใหม่รอคัด 335 ชิ้น"
    state, sent, _ = ask(reply(text, trip_id=2), question="รถไปนครราชสีมากับเชียงใหม่ รอคัดเท่าไร")
    assert len(sent) == 1 and state["answer"]["text"] == text


def test_a_short_thai_place_name_inside_a_sentence_is_not_a_truck():
    loei = {**TRUCKS[1], "trip_id": 3, "hub_th": "เลย", "hub_en": "Loei"}
    text = "รถไปนครราชสีมา รอคัด 367 ชิ้น"
    state, sent, _ = ask(reply(text, trip_id=1), question="บอกมาเลย คันไหนเสี่ยง", trucks=[TRUCKS[0], loei])
    assert len(sent) == 1 and state["answer"]["text"] == text


def test_a_field_name_in_the_text_is_sent_back():
    text = "Nakhon Ratchasima has 367 parcels in waiting_sort."
    hub = {**TRUCKS[0], "hub_en": "Nakhon Ratchasima"}
    fixed = text.replace("in waiting_sort", "waiting to be sorted")
    state, sent, _ = ask(reply(text, trip_id=1), reply(fixed, trip_id=1), question="Which?", trucks=[hub])
    assert "waiting_sort is an internal name" in json.dumps(sent[1][-1]) and state["answer"]["text"] == fixed


@pytest.mark.parametrize("library", ["httpx", "httpx2"])
def test_a_timeout_is_a_model_error_whichever_http_library_the_sdk_uses(monkeypatch, library):
    """The page then answers from the fixed query; a timeout that is not caught here is an error page."""
    timeout = pytest.importorskip(library).ReadTimeout("the model took too long")

    def slow(*args, **kwargs):
        raise timeout

    monkeypatch.setattr("google.genai.models.Models.generate_content", slow)
    with pytest.raises(ModelError, match="ReadTimeout"):
        gemini("key", "model")([{"role": "user", "parts": [{"text": "hi"}]}])


def test_the_model_reads_a_cause_in_words_and_its_figures_still_trace():
    text = "รถไปนครราชสีมารอคัด 367 ชิ้น เพราะเครื่องคัดแยกหยุดตั้งแต่ 19:55 ถึง 20:30"
    state, sent, _ = ask(reply(text, trip_id=1, causes=["sorter_down"]), trucks=HELD)
    told = sent[0][0]["parts"][0]["text"]
    assert words(STOP, "th") in told and STOP["source"] not in told
    assert any("sorter_outage" in n["source"] for n in state["answer"]["numbers"])


def test_a_reply_that_is_not_accepted_is_kept_with_the_reason():
    state, _, _ = ask(reply("รอคัด 400 ชิ้น"), reply("รอคัด 401 ชิ้น"))
    assert [r["text"] for r in state["rejected"]] == ["รอคัด 400 ชิ้น", "รอคัด 401 ชิ้น"]
    assert "400" in state["rejected"][0]["why"]


def test_the_queue_of_the_whole_center_can_be_stated():
    floor = {**FLOOR, "queues": {"unload": 300, "induct": 40, "manual_sort": 2}}
    state, sent, _ = ask(reply("ตอนนี้ทั้งศูนย์มีของรอ 342 ชิ้น"), question="ตอนนี้คิวรวมทั้งศูนย์มีกี่ชิ้น", floor=floor)
    assert '"waiting_total":342' in sent[0][0]["parts"][0]["text"]
    assert state["answer"]["model"] == "scripted"
    assert state["answer"]["numbers"] == [{"value": "342", "source": "kpi.parcel_progress (รอคิว รวมทุกจุด)"}]


def test_the_model_is_told_whose_records_it_reads():
    for extra, said in (({}, "simulated"), ({"own_data": True}, "own records")):
        _, sent, _ = ask(reply("ขนลง 31,365 ชิ้น"), floor={**FLOOR, **extra})
        assert said in json.dumps(sent[0][0]["parts"][0]["text"])
        assert ("simulated" in sent[0][0]["parts"][0]["text"]) == (not extra)
    assert "simulated" not in SYSTEM
