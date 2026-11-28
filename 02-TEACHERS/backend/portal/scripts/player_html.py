"""Pin the response's asset base without rewriting authored HTML.

This is a lexical transformation, not an HTML sanitizer. The player CSP and
browser sandbox remain the security boundary. Only complete base tag tokens in
ordinary markup are removed; comments, raw text, template and foreign contents
retain their exact source text. A head is trusted only after document prefix
markup and opening html tags. Other preceding text/markup uses an earlier
insertion point, so an ignored or inert head cannot receive the forced base.
All indexes refer to the original string.

The scanner advances monotonically. It never searches the remaining document
once per tag, and each character is inspected a bounded number of times. Tag
attributes use HTML's quote states, rather than a length-limited regex.
"""
from dataclasses import dataclass, field
from html import escape


_SPACE = "\t\n\f\r "
_NAME_END = _SPACE + "/>"
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_RAW_TEXT = frozenset({"script", "style", "title", "textarea", "xmp", "iframe",
                       "noembed", "noframes", "noscript", "plaintext"})


def _letter(character):
    return "a" <= character <= "z" or "A" <= character <= "Z"


@dataclass
class _Scan:
    base_spans: list = field(default_factory=list)
    head_end: int | None = None
    prefix_end: int = 0
    work_units: int = 0


def _tag(text, start, scan):
    """Return (end, ASCII name, closing), or consume an incomplete tag to EOF."""
    length = len(text)
    index = start + 1
    closing = index < length and text[index] == "/"
    if closing:
        index += 1
    name_start = index
    while index < length and text[index] not in _NAME_END:
        scan.work_units += 1
        index += 1
    name = text[name_start:index].translate(_ASCII_LOWER)
    scan.work_units += index - name_start
    state = "before-name"
    while index < length:
        scan.work_units += 1
        character = text[index]
        index += 1
        if state == "quoted-double":
            if character == '"':
                state = "after-quoted"
        elif state == "quoted-single":
            if character == "'":
                state = "after-quoted"
        elif character == ">":
            return index, name, closing
        elif state == "before-value":
            if character in _SPACE:
                continue
            state = ("quoted-double" if character == '"' else
                     "quoted-single" if character == "'" else "unquoted")
        elif state == "unquoted":
            if character in _SPACE:
                state = "before-name"
        elif state == "attribute-name":
            if character == "=":
                state = "before-value"
            elif character in _SPACE:
                state = "after-name"
            elif character == "/":
                state = "before-name"
        elif state == "after-name":
            if character == "=":
                state = "before-value"
            elif character not in _SPACE + "/":
                state = "attribute-name"
        else:  # before-name, after-quoted, or a self-closing slash
            if character not in _SPACE + "/":
                state = "attribute-name"
    # The HTML tokenizer discards a tag still in an attribute/name state at EOF.
    # Leave its source untouched; it cannot establish an active document base.
    return length, None, closing


def _comment_end(text, index, scan):
    length = len(text)
    if text.startswith(">", index):
        return index + 1
    if text.startswith("->", index):
        return index + 2
    while index < length:
        scan.work_units += 1
        if text.startswith("-->", index):
            return index + 3
        if text.startswith("--!>", index):
            return index + 4
        index += 1
    return length


def _declaration_end(text, index, scan):
    while index < len(text):
        scan.work_units += 1
        character = text[index]
        index += 1
        if character == ">":
            return index
    return index


def _cdata_end(text, index, scan):
    while index < len(text):
        scan.work_units += 1
        if text.startswith("]]>", index):
            return index + 3
        index += 1
    return index


def _doctype_end(text, index, scan):
    """Skip a doctype, respecting quotes only in public/system identifiers."""
    state = "before-name"
    quote = None
    while index < len(text):
        scan.work_units += 1
        character = text[index]
        index += 1
        if state == "quoted":
            if character == quote:
                state = "after-public" if quote_kind == "public" else "after-system"
            continue
        if character == ">":
            return index, True
        if state == "bogus":
            continue
        if state == "before-name":
            if character not in _SPACE:
                state = "name"
        elif state == "name":
            if character in _SPACE:
                state = "after-name"
        elif state == "after-name":
            if character in _SPACE:
                continue
            keyword = text[index - 1:index + 5].translate(_ASCII_LOWER)
            if keyword in {"public", "system"}:
                index += 5
                scan.work_units += 5
                state = "before-" + keyword
            else:
                state = "bogus"
        elif state in {"before-public", "before-system", "after-public"}:
            if character in _SPACE:
                continue
            if character in "\"'":
                quote = character
                quote_kind = "public" if state == "before-public" else "system"
                state = "quoted"
            else:
                state = "bogus"
        elif state == "after-system" and character not in _SPACE:
            state = "bogus"
    return index, False


def _end_tag_at(text, index, name):
    # Fixed-size lookahead, ASCII folding only. Never fold the source string.
    end = index + 2 + len(name)
    return (text.startswith("</", index)
            and text[index + 2:end].translate(_ASCII_LOWER) == name
            and end < len(text) and text[end] in _NAME_END)


def _raw_end(text, index, name, scan):
    """Skip raw text, including HTML's escaped/double-escaped script states."""
    if name == "plaintext":
        scan.work_units += len(text) - index
        return len(text)
    state = "data"
    word = ""
    while index < len(text):
        scan.work_units += 1
        character = text[index]
        # Both script data and escaped script data recognize a real end tag.
        if (character == "<" and state not in {"double", "double-dash", "double-dash-dash",
                                               "double-less", "double-end"}
                and _end_tag_at(text, index, name)):
            end, found, closing = _tag(text, index, scan)
            if found == name and closing:
                return end
            return len(text)
        if name != "script":
            index += 1
            continue
        if state == "data":
            if text.startswith("<!--", index):
                state = "escaped-dash-dash"
                index += 4
                continue
        elif state == "escaped":
            if character == "-":
                state = "escaped-dash"
            elif character == "<":
                state = "escaped-less"
        elif state == "escaped-dash":
            state = ("escaped-dash-dash" if character == "-" else
                     "escaped-less" if character == "<" else "escaped")
        elif state == "escaped-dash-dash":
            if character != "-":
                state = "data" if character == ">" else "escaped-less" if character == "<" else "escaped"
        elif state == "escaped-less":
            if _letter(character):
                word = character.translate(_ASCII_LOWER)
                state = "double-start"
            else:
                state = "escaped"
                continue  # Reconsume this character in the escaped state.
        elif state in {"double-start", "double-end"}:
            if _letter(character):
                # Only equality to 'script' matters; keep the buffer bounded.
                word = (word + character.translate(_ASCII_LOWER)) if len(word) < 7 else word
            elif character in _SPACE + "/>":
                if state == "double-start":
                    state = "double" if word == "script" else "escaped"
                else:
                    state = "escaped" if word == "script" else "double"
            else:
                state = "escaped" if state == "double-start" else "double"
                continue
        elif state == "double":
            if character == "-":
                state = "double-dash"
            elif character == "<":
                state = "double-less"
        elif state == "double-dash":
            state = "double-dash-dash" if character == "-" else "double-less" if character == "<" else "double"
        elif state == "double-dash-dash":
            if character != "-":
                state = "data" if character == ">" else "double-less" if character == "<" else "double"
        elif state == "double-less":
            if character == "/":
                word = ""
                state = "double-end"
            else:
                state = "double"
                continue
        index += 1
    return index


def _scan_html(text):
    scan = _Scan()
    index = 0
    # UTF-8 decoding removes exactly one initial BOM in the browser. Keep it
    # first in the response and do not let it demote a following doctype/head.
    if text.startswith("\ufeff"):
        scan.prefix_end = 1
        index = 1
        scan.work_units += 1
    template_depth = 0
    foreign = []
    foreign_counts = {"svg": 0, "math": 0}
    head_eligible = True
    prefix = True
    while index < len(text):
        scan.work_units += 1
        if text[index] != "<":
            if text[index] not in _SPACE:
                # Chromium 151 keeps standards mode when U+0000 precedes
                # <!doctype html>. Other non-space characters end that prefix.
                # U+0000 still drops head trust so a later <head> is not used.
                if text[index] != "\0":
                    prefix = False
                head_eligible = False
            index += 1
            continue
        if text.startswith("<!--", index):
            index = _comment_end(text, index + 4, scan)
            continue
        if foreign and text.startswith("<![CDATA[", index):
            index = _cdata_end(text, index + 9, scan)
            continue
        if text.startswith("<!", index) or text.startswith("<?", index):
            doctype = text[index:index + 9].translate(_ASCII_LOWER) == "<!doctype"
            if doctype:
                index, complete = _doctype_end(text, index + 9, scan)
            else:
                index = _declaration_end(text, index + 2, scan)
                complete = False
            if prefix and complete:
                scan.prefix_end = index
            continue
        tag_start = index
        name_start = index + (2 if text.startswith("</", index) else 1)
        if name_start >= len(text) or not _letter(text[name_start]):
            prefix = False
            head_eligible = False
            index += 1
            continue
        index, name, closing = _tag(text, index, scan)
        prefix = False
        if not name:
            continue
        if name in {"svg", "math"}:
            if not closing:
                foreign.append(name)
                foreign_counts[name] += 1
                head_eligible = False
            elif foreign_counts[name]:
                # A conservative foreign-content boundary: HTML integration
                # points remain untouched as well. Once such content precedes
                # the head, force_base inserts before it rather than trusting
                # a later head-looking token or an incomplete tree model.
                while foreign:
                    scan.work_units += 1
                    popped = foreign.pop()
                    foreign_counts[popped] -= 1
                    if popped == name:
                        break
        if name == "template":
            template_depth = max(0, template_depth - 1) if closing else template_depth + 1
            if not closing:
                head_eligible = False
        elif not template_depth and not foreign and name == "base":
            scan.base_spans.append((tag_start, index))
        elif (not template_depth and not foreign and head_eligible and name == "head"
              and not closing and scan.head_end is None):
            scan.head_end = index
        # Tree insertion modes such as select and frameset may ignore a later
        # head/base token. Only the ordinary document prefix is safe to trust;
        # a lexer must not attempt to guess the browser's current DOM context.
        if name != "html" or closing:
            head_eligible = False
        if not closing and name in _RAW_TEXT:
            index = _raw_end(text, index, name, scan)
    return scan


def force_base(html, base_href):
    """Insert the response's first active asset base, preserving other source."""
    text = html or ""
    scan = _scan_html(text)
    insertion = scan.head_end if scan.head_end is not None else scan.prefix_end
    tag = '<base href="' + escape(base_href, quote=True) + '">'
    addition = "\n" + tag if insertion else tag + "\n"
    pieces = []
    cursor = 0
    inserted = False
    for start, end in scan.base_spans:
        if not inserted and insertion <= start:
            pieces.extend((text[cursor:insertion], addition))
            cursor = insertion
            inserted = True
        pieces.append(text[cursor:start])
        cursor = end
    if not inserted:
        pieces.extend((text[cursor:insertion], addition))
        cursor = insertion
    pieces.append(text[cursor:])
    return "".join(pieces)
