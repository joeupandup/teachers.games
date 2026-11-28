"""Lesson checks shared by the maker and every delivery channel."""
from decimal import Decimal
from pathlib import Path
import re
import unicodedata

from ...vendor.lesson_text_reader import lesson_text_reader as shared_reader
from .. import cartridges as legacy
from ..lesson_library.snorm import T2S
from . import consumer_safety, format, review, teacher_identity, teacher_safety, text, views

_CHECKER = "cbg-lesson-check/5"
_DATA = Path(__file__).parent / "data"
_CONFUSABLE = str.maketrans(
    "аасԁеһіјӏорԛѕхуАВСЕНІЈКМОРЅТХΥΑΒΕΗΙΚΜΝΟΡΤΧ",
    "aacdehijlopqsxyABCEHIJKMOPSTXYABEHIKMNOPTX",
)
_TITLE_NAME = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Teacher)\.?\s+[A-Z][a-z]{2,}\b")
_WORD = re.compile(r"\b[A-Za-z]{2,}(?:-[A-Za-z]{2,})?\b")
_HAN_RUN = re.compile(r"[\u3400-\u9fff]+")
_NO_SPACE = {"zh-TW", "zh-Hans", "ja", "th"}
BOOK_SOURCES = frozenset({"book-pages", "book-rewritten"})
_SOURCE = {"teacher-notes", "unknown", *BOOK_SOURCES}
_RETOLD = re.compile(r"^retold from (?:(?:the|my|a) )?(?:pages?|books?|textbooks?)\b")
_SUBJECT = {"english": "english", "phonics": "phonics", "maths": "maths", "math": "maths",
            "science": "science", "social studies": "social-studies", "social-studies": "social-studies",
            "mandarin": "mandarin", "國語": "mandarin", "普通話": "mandarin", "普通话": "mandarin", "other": "general", "general": "general",
            "other-language": "other-language"}


def review_versions():
    """Bind delivery decisions to both versions of the current checker."""
    return {"teacher": _CHECKER, "consumer_policy": consumer_safety.POLICY_SHA256,
            "consumer_unicode": consumer_safety.UNICODE_SHA256,
            "consumer_reference": consumer_safety.REFERENCE_SHA256}


def _read_words(name):
    return {part.casefold() for line in (_DATA / name).read_text(encoding="utf-8").splitlines()
            if not line.startswith("#") for part in line.split()}


_GIVEN = _read_words("en_given_names.txt")
_HAN_SURNAMES = _read_words("han_surnames.txt")
_HAN_GIVEN = _read_words("han_given_chars.txt")
_HAN_GIVEN_NORMALIZED = {name.translate(T2S) for name in _HAN_GIVEN}
_HAN_SURNAMES_NORMALIZED = {name.translate(T2S) for name in _HAN_SURNAMES}
_SURNAMES = _read_words("romanised_surnames.txt")
_COMMON_NAMES = frozenset("""april august autumn bill brook brooke dawn faith grace frank hazel hope jack june
                         mark may rose ruby summer violet will young amber clay cliff holly pearl lily""".split())


def _strings(value, path=()):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, (*path, index))
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, (*path, key))


def _field_names(field):
    hits = {}
    raw = unicodedata.normalize("NFKC", field)
    for match in _TITLE_NAME.finditer(raw):
        hits.setdefault(match.group().casefold(), match.group())
    words = _WORD.findall(raw)
    for word in words:
        folded = word.casefold()
        if (folded in _GIVEN and folded not in _COMMON_NAMES and word[0].isupper()
                or folded in {"yuting", "minghui", "yuchen", "jolin"}):
            hits.setdefault(folded, word)
    for left, right in zip(words, words[1:]):
        if ((left.casefold() in _GIVEN and right.casefold() in _SURNAMES)
                or (left.casefold() in _SURNAMES and "-" in right)):
            hit = left + " " + right
            hits.setdefault(hit.casefold(), hit)
    for run in _HAN_RUN.findall(raw):
        for index, surname in enumerate(run):
            if surname not in _HAN_SURNAMES:
                continue
            rest = run[index + 1:]
            if rest.startswith(("老師", "老师", "同學", "同学", "先生", "小姐")):
                hit = surname + rest[:2]
            elif len(rest) >= 2 and all(char in _HAN_GIVEN for char in rest[:2]):
                hit = surname + rest[:2]
            else:
                continue
            hits.setdefault(hit, hit)
    for hit in teacher_identity.additional_names(raw, given=_GIVEN, surnames=_SURNAMES,
            han_given=_HAN_GIVEN_NORMALIZED, han_surnames=_HAN_SURNAMES_NORMALIZED):
        hits.setdefault(hit.casefold(), hit)
    return list(hits.values())


def _name_fields(lesson):
    for path, field in _strings(format.game_view(lesson)):
        if path[0] in {"format", "ready", "taught_in", "meanings_in", "requires"}:
            continue
        hits = _field_names(field)
        if hits:
            yield path, field, hits


def names(lesson):
    """Potential names for the maker's review. Delivery never sends this list to a board."""
    return list(dict.fromkeys(hit for _path, _field, hits in _name_fields(lesson) for hit in hits))[:100]


def _matching_text(tiles, target, taught):
    joiner = "" if taught in _NO_SPACE else " "
    return joiner.join(tiles) == (target.replace(" ", "") if not joiner else target)


def _probe(value):
    text = legacy._probe(value).casefold().translate(_CONFUSABLE)
    return "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in text)


def _text_checks(lesson, metadata):
    for path, value in _strings({**format.game_view(lesson), **metadata}):
        if path[0] in {"format", "ready", "taught_in", "meanings_in", "requires", "subject"}:
            continue
        probe = _probe(value)
        if legacy._MARKUP.search(probe):
            yield text.problem("markup", "Use plain text here.", path=path)
        if any(separator in value for separator in ("｜", "\t")):
            yield text.problem("separator-in-field", "A separator cannot appear inside this field.", path=path)
        if len(path) > 2 and path[2] in {"wrong", "fills", "also_right", "also"} and (";" in value or "；" in value):
            yield text.problem("semicolon-in-list", "Put each answer after its own separator.", path=path)


def _joined_groups(lesson):
    for section, field in (("orders", "items"), ("magnets", "tiles"), ("stories", "pages")):
        for index, group in enumerate(lesson.get(section, ())):
            values = [item["text"] if isinstance(item, dict) else item for item in group[field]]
            yield (section, index), values
    for index, group in enumerate(lesson.get("sorts", ())):
        for bin_ in group["bins"]:
            yield ("sorts", index), [item["text"] for item in bin_["items"]]
    for index, item in enumerate(lesson["sentences"]):
        if "tiles" in item:
            yield ("sentences", index), item["tiles"]


def _content_checks(lesson):
    taught = lesson["taught_in"]
    groups = lesson["groups"]
    if len({format.fold(group) for group in groups}) != len(groups):
        yield text.problem("duplicate-groups", "Each topic needs a different name.", path=("groups",))
    for section in ("cards", "sentences", "questions"):
        for index, item in enumerate(lesson[section]):
            if item.get("group") and item["group"] not in groups:
                yield text.problem("bad-value", "Add the topic to the lesson.", path=(section, index, "group"))
    for index, item in enumerate(lesson["sentences"]):
        path = ("sentences", index, "text")
        gaps = item["text"].count("___")
        if gaps > 1:
            yield text.problem("more-than-one-gap", "A sentence may have one gap.", path=path)
        if gaps and not item["fills"]:
            yield text.problem("gap-without-fills", "Give an answer for the gap.", path=path)
        if item["fills"] and not gaps:
            yield text.problem("fills-without-gap", "Add a gap or remove the possible answers.", path=path)
        if "tiles" in item:
            filled = item["text"].replace("___", next(iter(item["fills"]), ""), 1)
            if not any(_matching_text(item["tiles"], built, taught) for built in (item["text"], filled)):
                yield text.problem("tiles", "The pieces must join to make the sentence.", path=path)
    for index, item in enumerate(lesson["questions"]):
        path = ("questions", index)
        right = {format.fold(answer) for answer in (item["answer"], *item.get("also_right", ()))}
        wrong = {format.fold(answer) for answer in item["wrong"]}
        if right & wrong:
            yield text.problem("answer-also-wrong", "A right answer is also in the other answers.", path=path)
        yield from _check_tiles_key(item, "q", path, taught)
    for set_no, group in enumerate(lesson.get("prompts", ())):
        for index, item in enumerate(group["items"]):
            yield from _check_tiles_key(item, "text", ("prompts", set_no, "items", index), taught)
    for section, side, maximum in (("true_false", "items", 200), ("pairs", "items", 200)):
        if sum(len(group[side]) for group in lesson.get(section, ())) > maximum:
            yield text.problem("too-many", "There are too many items in this section.", path=(section,))
    for index, group in enumerate(lesson.get("true_false", ())):
        if {item["truth"] for item in group["items"]} != {True, False}:
            yield text.problem("bad-value", "Include both true and false statements.", path=("true_false", index))
        labels = group.get("labels")
        if labels and format.fold(labels["true"]) == format.fold(labels["false"]):
            yield text.problem("duplicate-items", "Use two different button names.", path=("true_false", index))
    for index, group in enumerate(lesson.get("pairs", ())):
        yield from _duplicates((item["left"] for item in group["items"]), ("pairs", index))
        yield from _duplicates((item["right"]["text"] for item in group["items"]), ("pairs", index))
    for index, group in enumerate(lesson.get("sorts", ())):
        values = [item["text"] for bin_ in group["bins"] for item in bin_["items"]]
        if len(values) > 120:
            yield text.problem("too-many", "Use at most 120 items in one sort.", path=("sorts", index))
        yield from _duplicates(values, ("sorts", index))
        yield from _duplicates((bin_["name"] for bin_ in group["bins"]), ("sorts", index))
    for section in ("orders", "opinions"):
        for index, group in enumerate(lesson.get(section, ())):
            yield from _duplicates((item["text"] for item in group["items"]), (section, index))
            if "baskets" in group:
                yield from _duplicates((basket["name"] for basket in group["baskets"]), (section, index))
    for index, group in enumerate(lesson.get("values", ())):
        values = [Decimal(str(item["value"])) for item in group["items"]]
        if any(value != round(value, 2) for value in values) or len(set(values)) == 1:
            yield text.problem("bad-value", "Use different values with at most two decimal places.",
                               path=("values", index))
        elif len(set(values)) < len(values):
            yield text.problem("equal-values", "Some of these numbers are the same.", path=("values", index),
                               severity="amber")
    for index, group in enumerate(lesson.get("stories", ())):
        gap_words = []
        for page in group["pages"]:
            gaps = views._GAP.findall(page)
            if len(gaps) > 12:
                yield text.problem("too-many", "Use at most 12 gaps on a story page.", path=("stories", index))
            gap_words.extend(gaps)
        if {format.fold(word) for word in gap_words} & {format.fold(word) for word in group.get("extra", ())}:
            yield text.problem("duplicate-items", "An extra word is already a gap answer.", path=("stories", index))


def _duplicates(values, path):
    folded = [format.fold(value) for value in values]
    if len(folded) != len(set(folded)):
        yield text.problem("duplicate-items", "Use each item once in this section.", path=path)


def _check_tiles_key(item, field, path, taught):
    if "tiles" in item and not _matching_text(item["tiles"], item[field], taught):
        yield text.problem("tiles", "The pieces must join to make the question.", path=(*path, "tiles"))
    if "key" in item:
        words = item.get("tiles") or item[field].split()
        key = views.word_key(item["key"])
        if not key or key not in {views.word_key(word) for word in words}:
            yield text.problem("key-not-in-text", "Use a key word from the question.", path=(*path, "key"))


def _ambers(lesson, asks, repeated, cut):
    cuts = views.cuts(asks, lesson["taught_in"])
    yield from (
        text.problem(kind, message, severity="amber")
        for applies, kind, message in (
            (lesson["taught_in"] != "en", "teacher-reads", "The card will say Teacher reads."),
            (cuts["different_word_count"] < 4, "few-words", "There are few words for word games."),
            (sum(key is not None for key in cuts["keys"]) < 4, "few-keys", "There are few key words for word games."),
            (not 2 <= cuts["first_word_group_count"] <= 8, "one-group", "The questions use too few or too many first words to group that way."),
            (any(key is None for key in cuts["keys"]), "no-key", "Some questions have no key word."),
            (cuts["shared_key"], "shared-key", "Some questions share a key word."),
            (cuts["mixed"], "mixed-forms", "Read the mixed word orders before using them."),
            (repeated, "repeated-item", "Repeated questions are asked once."),
            (cut, "long-ask-list", "The game can use the first 300 things to ask."),
        ) if applies
    )
    for item in asks:
        if len(item["text"]) > 60:
            section, set_no, index = item["src"].split("/")
            path = (section, int(index)) if section in {"questions", "sentences", "words"} else (
                section, int(set_no), "items", int(index))
            yield text.problem("long-item", "This line is longer than 60 characters.", severity="amber", path=path)


def _structure(lesson, *, view=None, advice=True):
    """Check an assembled lesson; name review is an author-side action only."""
    if not isinstance(lesson, dict):
        return [text.problem("unreadable", "This lesson could not be read.")]
    if view is None:
        view = ("storedLesson" if "meta" in lesson else "sharedLesson" if "share" in lesson else "gameView")
    share = lesson.get("share")
    share = share if isinstance(share, dict) else {}
    if view != "readyMadeLesson" and (lesson.get("ready") or str(share.get("id", "")).startswith("starter.")):
        if not (view == "gameView" and lesson.get("ready") == "starter.standard.questions"):
            return [text.problem("claims-ready-made", "This lesson cannot use a ready-made ID.")]
    try:
        format.validate(lesson, view)
    except format.LessonFormatError as error:
        if error.reason == "cannot-start":
            return [text.problem("nothing-to-ask", "Add at least one thing to ask.")]
        kind = {"maxLength": "over-limit", "maxItems": "too-many", "minLength": "empty"}.get(error.rule, error.reason)
        if error.reason == "unreadable" and not lesson.get("title"):
            kind = "no-title"
        return [text.problem(kind, "Check this field before saving.", path=error.path)]
    if view == "readyMadeLesson":
        lesson = format.game_view(lesson)
    lesson = format.game_view(lesson) | ({"meta": lesson["meta"]} if "meta" in lesson else {})
    metadata = {key: lesson.get("meta", {}).get(key, "") for key in ("from", "level", "subject")}
    safety = list(_text_checks(lesson, metadata))
    for path, fields in _joined_groups(lesson):
        probes = [_probe(field) for field in fields]
        if legacy._MARKUP.search("".join(probes)):
            safety.append(text.problem("markup", "Use plain text here.", path=path))
    safety.extend(_content_checks(lesson))
    asks, repeated, cut = views.ask_list(lesson)
    if not asks:
        safety.append(text.problem("nothing-to-ask", "Add at least one thing to ask."))
    elif advice:
        safety.extend(_ambers(lesson, asks, repeated, cut))
    ages = lesson.get("meta", {}).get("ages")
    if ages and ages["min"] > ages["max"]:
        safety.append(text.problem("bad-value", "Use the youngest age first.", path=("meta", "ages")))
    voice = lesson.get("meta", {}).get("voice", {})
    if voice.get("state") == "ready" and not voice.get("pack"):
        safety.append(text.problem("bad-value", "The voice pack is missing.", path=("meta", "voice")))
    return safety



def _mark(kind, message, path, *, scope, severity="red"):
    return {**text.problem(kind, message, path=path, severity=severity), "scope": scope}


def _consumer_marks(lesson):
    for path, ids in consumer_safety.lesson_errors(lesson).items():
        for identifier in ids:
            yield _mark(identifier, "This text holds a link, address or blocked word.",
                        path, scope="consumer")


def _teacher_marks(lesson):
    for path, value in _strings(format.game_view(lesson)):
        if path[0] in {"format", "ready", "taught_in", "meanings_in", "requires"}:
            continue
        card = lesson["cards"][path[1]] if len(path) > 2 and path[0] == "cards" else None
        contextual = teacher_safety.contextual_term(
            value, word_has_context=bool(card and (card.get("meaning") or card.get("group"))),
        )
        for issue in (teacher_safety.number_or_contact(value), contextual):
            if issue:
                identifier, severity = issue
                yield {**_mark(identifier, "Review this line before sharing.", path,
                               scope="teacher", severity=severity), "content": value}
    for path, fields in _joined_groups(lesson):
        if teacher_safety.number_or_contact("".join(fields), joined=True):
            yield _mark("number-review", "Review these numbers together.", path,
                        scope="teacher", severity="amber")


def checks(lesson, *, view=None, advice=True):
    """Content rules common to play and export. Includes no teacher-only name or term checks."""
    problems = [{**problem, "scope": "structure"} for problem in _structure(lesson, view=view, advice=advice)]
    if not isinstance(lesson, dict) or any(
        problem["severity"] == "red" and problem["id"] in {"too-big", "over-limit", "too-many", "format"}
        for problem in problems
    ):
        return problems
    red_marks = list(_consumer_marks(lesson))
    red_paths = {tuple(mark["path"]) for mark in red_marks}
    return [mark for mark in problems if not (
        mark["id"] == "unreadable" and tuple(mark["path"]) in red_paths
    )] + red_marks


def refusal(problems):
    """Map current blocking marks to the FM3 local refusal reason."""
    blockers = [mark for mark in problems if mark["severity"] == "red" and mark["scope"] != "teacher"]
    shape = {mark["id"] for mark in blockers if mark["scope"] == "structure"}
    if "format" in shape:
        return {"reason": "format"}
    if shape & {"limit", "too-big", "over-limit", "too-many"}:
        return {"reason": "too-big"}
    if shape - {"nothing-to-ask"}:
        return {"reason": "unreadable"}
    red = sorted({mark["id"] for mark in blockers
                  if mark["scope"] == "consumer" and mark["id"] in consumer_safety.RED_IDS})
    if red:
        return {"reason": "checks", "red": red}
    if "nothing-to-ask" in shape:
        return {"reason": "cannot-start"}
    return None


def play_checks(lesson):
    """Private portal preview applies current content rules without scanning names."""
    return checks(lesson) + list(_teacher_marks(lesson))


def safety(lesson, *, names_confirmed=False, problems=(), checked_text=False):
    """Return current structure, consumer and teacher marks with a separate hold and title advice."""
    marks = [{"scope": "structure", **problem} for problem in problems]
    if lesson is None:
        return {"problems": marks, "names": [], "name_hold": False, "name_dismissible": False,
                "title_advice": review.title_advice("")}
    if not checked_text:
        marks.extend(checks(lesson))
    marks.extend(_teacher_marks(lesson))
    found = []
    plausible = False
    for path, field, hits in _name_fields(lesson):
        found.extend(hits)
        plausible |= any(not review.false_positive(field, hit) for hit in hits)
        marks.append(_mark("name-held", "Check this line for pupil names and personal details.",
                           path, scope="teacher", severity="amber"))
    unique = list(dict.fromkeys(found))[:100]
    return {"problems": marks, "names": unique, "name_hold": bool(unique and (plausible or not names_confirmed)),
            "name_dismissible": bool(unique and not plausible),
            "title_advice": review.title_advice(lesson.get("title", ""))}


def book_evidence(source):
    """Read source declarations even after the reader has reached its display note limit."""
    in_section = False
    for raw in re.split(r"\r\n|[\r\n]", source.removeprefix("\ufeff")):
        line, _ = shared_reader.tidy_source(shared_reader.strip_markup(raw))
        if line in shared_reader.DATA["starts"] or line in shared_reader.DATA["ends"]:
            in_section = False
            continue
        if len(shared_reader.split_fields(line)) > 1:
            continue
        label, value = shared_reader.split_colon(line)
        header = shared_reader.HEADERS.get(shared_reader.folding(label))
        if label in shared_reader.SECTIONS:
            in_section = True
        elif value and (
            (header == "from" and not in_section)
            or (shared_reader.folding(label) == "note" and _RETOLD.match(shared_reader.folding(value)))
        ):
            return True
    return False


def _metadata(raw, form, problems, *, has_book_evidence):
    aged = form.get("ages") or raw.get("ages", "")
    meta = {}
    if aged:
        match = re.fullmatch(r"\s*(\d{1,2})(?:\s*[-–—~至到]\s*(\d{1,2}))?\s*", aged)
        if match and 2 <= int(match[1]) <= int(match[2] or match[1]) <= 18:
            meta["ages"] = {"min": int(match[1]), "max": int(match[2] or match[1])}
        else:
            problems.append(text.problem("bad-value", "Use ages from 2 to 18, youngest first.", path=("ages",)))
    subject = form.get("subject") or raw.get("subject", "")
    if subject:
        subject = _SUBJECT.get(format.fold(subject))
        if subject not in format.SCHEMA["$defs"]["subject"]["enum"]:
            problems.append(text.problem("bad-value", "Choose one of the subjects.", path=("subject",)))
        else:
            meta["subject"] = subject
    for key in ("level", "from"):
        if value := form.get(key) or raw.get(key, ""):
            meta[key] = format.scrub_text(value)[0]
    source = form.get("source") or "unknown"
    if source not in _SOURCE:
        problems.append(text.problem("bad-value", "Choose where the lesson came from.", path=("source",)))
        source = "unknown"
    if (has_book_evidence or meta.get("from")) and source not in BOOK_SOURCES:
        source = "book-rewritten"
    meta["source"] = {"made_from": source, "made_with": "chat-tool" if form.get("mode") == "paste" else "typed"}
    return meta


def _reader_mark(problem):
    path = consumer_safety.pointer_path(problem["path"])
    kind = problem["id"]
    messages = {
        "limit": "This lesson crosses a text or lesson size limit.",
        "no-title": "Add a title.",
        "nothing-to-ask": "Add at least one thing to ask.",
        "unreadable-line": "Check this line against the sample.",
        "pictures-left-out": "Pictures were left out.",
        "diagram-left-out": "Diagrams were left out.",
        "topics-merged": "These topics were combined.",
        "blocked-word": "Check this line for blocked words.",
        "link": "Remove the link before playing.",
        "email": "Remove the address before playing.",
    }
    return {**text.problem(kind, messages.get(kind, "Check this field before playing."),
                           line=problem["line"], path=path, severity=problem["severity"]),
            "scope": "consumer" if kind in consumer_safety.RED_IDS else "structure"}


def export_text(lesson, findings):
    """Write the checked game view once current author and consumer checks clear it."""
    if (lesson is None or findings["name_hold"]
            or any(mark["severity"] == "red" for mark in findings["problems"])):
        return None
    try:
        return shared_reader.to_text(format.game_view(lesson))
    except (ValueError, KeyError, TypeError):
        return None


def _line_for_mark(problem, lesson, lines, start):
    value = lesson
    for part in problem["path"]:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and isinstance(part, int) and part < len(value):
            value = value[part]
        else:
            return start
    if isinstance(value, str) and value:
        for offset, line in enumerate(lines):
            if value in line:
                return start + offset
    return start


def _candidate(lesson, diagnostics, source, lines, form, index, *, preamble_is_book):
    notes = diagnostics["notes"]
    problems = [_reader_mark(problem) for problem in diagnostics["problems"]]
    headers = {note["id"]: note["text"] for note in notes if note["id"] in shared_reader.PRIVATE_HEADERS}
    metadata = _metadata(headers, form, problems, has_book_evidence=preamble_is_book or book_evidence(source))
    if metadata.get("subject") == "phonics":
        lesson = {**lesson, "read_aloud": {**lesson.get("read_aloud", {}), "words": False}}
        problems.append(text.problem("phonics-voice-off", "Word sounds are off for phonics.", severity="amber"))
    # The text grammar owns the reader marks. Also apply the portal's playable-view rules
    # for cuts and word tiles before the teacher can export or deliver a checked record.
    if not any(problem["severity"] == "red" and problem.get("scope", "structure") == "structure"
               for problem in problems):
        problems.extend(_content_checks(lesson))
        asks, repeated, cut = views.ask_list(lesson)
        if asks:
            problems.extend(_ambers(lesson, asks, repeated, cut))
        else:
            problems.append(text.problem("nothing-to-ask", "Add at least one thing to ask."))
    findings = safety(lesson, problems=problems, checked_text=True)
    start = diagnostics["startLine"]
    normalized_lines = [shared_reader.unescape(shared_reader.tidy_source(shared_reader.strip_markup(line))[0])
                        for line in lines]
    for problem in findings["problems"]:
        if problem["line"] is None and problem["path"]:
            problem["line"] = _line_for_mark(problem, lesson, normalized_lines, start)
    findings["problems"].sort(key=lambda problem: problem["line"] or start)
    playable = not any(problem["severity"] == "red" and problem["scope"] != "teacher"
                       for problem in findings["problems"])
    return {**findings, "index": index, "start_line": start, "text": source,
            "lesson": lesson, "summary": views.summary(lesson), "draft": not playable,
            "source": metadata["source"]["made_from"], "metadata": metadata, "notes": notes,
            "notesLeftOut": diagnostics["notesLeftOut"], "notesShortened": diagnostics["notesShortened"],
            "export_text": export_text(lesson, findings)}


def inspect(reply, form=None):
    parsed = shared_reader.read_text(reply)
    candidates = []
    sources = parsed["lessonSources"]
    # A physical line is bounded by CR, LF or CRLF. Keep the exact original endings in saved text.
    lines = re.split(r"(?<=\n)|(?<=\r)(?!\n)", reply)
    preamble_is_book = len(sources) > 1 and book_evidence("".join(lines[:sources[0]["startLine"] - 1]))
    for index, (lesson, diagnostics) in enumerate(zip(parsed["lessons"], sources)):
        start = diagnostics["startLine"] - 1
        end = sources[index + 1]["startLine"] - 1 if index + 1 < len(sources) else len(lines)
        selected = lines[start:end]
        source = "".join(selected) if len(sources) > 1 else reply
        candidates.append(_candidate(lesson, diagnostics, source, selected, form or {}, index,
                                     preamble_is_book=preamble_is_book))

    fallback = {"lesson": None, "summary": None, "source": "unknown", "metadata": {},
                "text": reply, "start_line": 1, "draft": True, "export_text": None}
    if not candidates:
        problems = [_reader_mark(problem) for problem in parsed["problems"]]
        if not problems:
            problems.append(text.problem("no-lesson", "Use the sample to see a playable lesson."))
        fallback.update(safety(None, problems=problems))
    return {**(candidates[0] if candidates else fallback), "count": len(candidates),
            "notes": parsed["notes"], "notesLeftOut": parsed["notesLeftOut"],
            "notesShortened": parsed["notesShortened"], "candidates": candidates, "reader": parsed}
