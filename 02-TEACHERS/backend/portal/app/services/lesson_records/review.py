"""Names and private-save advice. Every delivery recomputes the current marks."""
import hmac
import re


# Contexts that identify a specific fictional character, never a bare name.
_FICTIONAL_CONTEXTS = ("alice in wonderland", "sherlock holmes", "jack and the beanstalk")
_GENERIC_WORDS = frozenset("""
    book chapter class english exam friday grade grammar lesson level list midterm my page part phonics practice
    questions quiz review sentence sentences spelling test thursday tuesday unit untitled vocabulary wednesday week words
""".split())
_GENERIC_MANDARIN = re.compile(r"(?:(?:第?[一二三四五六七八九十0-9]+[課冊上下])"
                              r"|(?:期中考|句型|單字|生字|複習|練習|考試|教案|課程))+")
_VOLUME = re.compile(r"[bglku]?[0-9]+[ab]?", re.ASCII)


def false_positive(value, hit):
    """A single known fictional label can be cleared independently of plausible names."""
    return any(value.casefold().strip(" .!?。！？") == label and hit.casefold() in label
               for label in _FICTIONAL_CONTEXTS)


def title_advice(value):
    value = value.casefold().strip()
    words = re.findall(r"[^\W_]+", value)
    generic = all(word in _GENERIC_WORDS or _VOLUME.fullmatch(word) for word in words)
    repeated = len(words) >= 3 and len(set(words)) * 2 <= len(words)
    if generic or repeated or _GENERIC_MANDARIN.fullmatch("".join(words)):
        return [{"id": "descriptive-title", "text": "Give this lesson a title that names its topic.", "path": ["title"]}]
    return []


def decision(key, data):
    if not key:
        return None
    if isinstance(key, str):
        key = key.encode("utf-8")
    return hmac.digest(key, data, "sha256").hex()


def confirmed(expected, submitted):
    return bool(expected and isinstance(submitted, str) and submitted.isascii()
                and hmac.compare_digest(expected, submitted))
