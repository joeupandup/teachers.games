"""One-way adapter between teacher input and the LudusBench 0.2 contract.

We construct the brief ourselves. No visitor can supply switches, hidden rules,
patterns, file paths or a scoring preset. Never send arbitrary runner text to Jinja.
"""
import re
import unicodedata

MAX_BYTES = 5000 * 1024
MAX_FILES = 200
LANGUAGES = ("en", "es", "ja", "ko", "ms-MY", "ru", "th", "vi", "zh-Hans", "zh-TW")
PLAY = ("starts", "ends", "freezes", "leaves", "buttons_fit", "random_full_score", "waiting_costs")
STUDY = ("A1", "A2", "A3", "L1", "L2", "L3", "L4", "F2", "F8", "P4", "P7", "P8", "P10", "S1", "S2", "S3")
STATES = {"pass", "fail", "not_measured", "left_to_person", "does_not_apply"}
REASONS = {"pupil_could_not_read", "time_ran_out", "key_covers_too_little",
           "question_only_in_picture", "play_not_supported", "no_brief",
           "no_answer_key", "engine_fault", "needs_real_browser"}
_PLAY_EXITS = {0: "no_problem_found", 3: "problem_found", 4: "not_measured"}
_BRIEF_EXITS = {0: "pass", 3: "fail", 4: "not_measured"}


class Invalid(ValueError):
    """The first argument is a fixed translation key."""


def validate_html(data):
    if len(data) > MAX_BYTES:
        raise Invalid("tooLarge")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Invalid("fileError") from None
    if ("\0" in text or not re.search(
            r"<(?:!doctype\s+html|html|head|body|script|button|main|div|canvas)\b", text, re.I)):
        raise Invalid("fileError")


def _line(value, max_chars=200):
    text = " ".join(value.split())
    if not text or len(text) > max_chars or any(unicodedata.category(c) in ("Cs", "Cc") for c in text):
        raise Invalid("briefError")
    return text


def make_brief(fields):
    if fields.get("mode") == "play":
        return None
    if fields.get("mode") != "brief":
        raise Invalid("briefError")
    goal = _line(fields.get("goal", ""))
    band, language = fields.get("band"), fields.get("language")
    if band not in ("A", "B", "C") or language not in LANGUAGES:
        raise Invalid("briefError")
    lines = [line for line in fields.get("key", "").splitlines() if line.strip()]
    if not 2 <= len(lines) <= 40:
        raise Invalid("keyError")
    seen = set()
    targets = []
    for line in lines:
        if line.count("|") != 1:
            raise Invalid("keyError")
        question, answer = map(_line, line.split("|"))
        name = unicodedata.normalize("NFKC", question).casefold()
        if name in seen:
            raise Invalid("keyError")
        seen.add(name)
        targets.append(dict(id=f"q{len(targets) + 1}", label=question, ask=[question], accept=[answer]))
    # The free-text goal records intent. The engine compares the supplied
    # question and answer pairs. It does not verify official standards.
    brief = {
        "schema_version": "0.2", "id": "private-game", "title": "Teacher's learning goal",
        "subject": "Classroom learning", "skill": goal, "band": band,
        "learner": {"language_of_instruction": language},
        "setting": {"mode": "individual", "device": "screen", "minutes": 10},
        "objective": goal, "prompt": {"text": "Practise this learning goal in the game. " + goal},
        "response": {"type": "choose", "presentation": "either"}, "targets": targets,
    }
    if fields.get("standard", "").strip():
        brief["curriculum"] = [{"framework": "Teacher reference",
                                "item": _line(fields["standard"]), "checked": False}]
    return brief


def _versions(result):
    v = result["versions"]
    runner = v["page_runner"]
    if (v["engine"] != "0.2.0" or v["result_format"] != "0.2" or v["contract"] != "1.1"
            or runner["name"] != "sim" or runner["library"] != "jsdom"
            or runner["version"] != "31.2.0" or not re.fullmatch(r"v\d+\.\d+\.\d+", v["node"])):
        raise ValueError("Unexpected worker or result version")
    return f"LudusBench {v['engine']} · {v['result_format']} / {v['contract']} · jsdom {runner['version']} · Node {v['node']}"


def report(result, code, with_key):
    """Keep only enumerated states and the version fields. Never store HTML,
    game transcripts, raw check notes, computed scores or answer keys here.
    """
    exits = _BRIEF_EXITS if with_key else _PLAY_EXITS
    if (code not in exits or exits[code] != result["outcome"] or result["schema_version"] != "0.2"
            or result["kind"] != ("game_result" if with_key else "play_result")):
        raise ValueError("Invalid engine reply")
    reason = result.get("reason")
    out = {"outcome": exits[code], "versions": _versions(result),
           "reason": reason if reason in REASONS else None, "rows": []}
    if with_key:
        if result["brief"].get("given") is not True or result["brief"].get("id") != "private-game":
            raise ValueError("Unexpected answer key")
        checks = {c["id"]: c for c in result["checks"]}
        for key in STUDY:
            item = checks[key]
            state = item["state"]
            if state not in STATES:
                raise ValueError("Unknown check state")
            out["rows"].append([key, state, state == "fail"])
        coverage = result.get("key_coverage")
        if coverage:
            used, total = coverage["from_key"], coverage["questions"]
            if type(used) is int and type(total) is int and 0 <= used <= total and total > 0:
                out["coverage"] = [used, total]
    else:
        if result["teaching"]["state"] != "not_measured":
            raise ValueError("Unexpected teaching assessment")
        answers = {f["id"]: f for f in result["findings"]}
        for key in PLAY:
            item = answers[key]
            state = item["answer"]
            if state not in {"yes", "no", "not_measured"}:
                raise ValueError("Unknown answer")
            out["rows"].append([key, state, state != "not_measured" and item["problem"] is True])
        for other in result.get("also", []):
            if other.get("check") in ("S3", "S4"):
                out["rows"].append([other["check"], "fail", True])
    return out
