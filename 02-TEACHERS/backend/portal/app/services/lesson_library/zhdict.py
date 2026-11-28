"""Portable Mandarin word spans, using the pinned segmenter and local width/script folding."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

import jieba

from .snorm import T2S, is_han

_TOKENIZER = jieba.Tokenizer()
_PRIVATE = ContextVar("private_lesson_words", default=False)


def available():
    return True


@lru_cache(maxsize=20_000)
def _cached_tokens(text):
    return _tokenize(text)


def _tokenize(text):
    folded = text.translate(T2S)
    return tuple((start, end) for _, start, end in _TOKENIZER.tokenize(folded, HMM=False))


def tokens(text):
    """Segment against the bundled dictionary with original code-point offsets."""
    return _tokenize(text) if _PRIVATE.get() else _cached_tokens(text)


@contextmanager
def without_cache():
    marker = _PRIVATE.set(True)
    try:
        yield
    finally:
        _PRIVATE.reset(marker)


def words(text):
    return tuple((start, end) for start, end in tokens(text)
                 if end - start > 1 and all(is_han(char) for char in text[start:end]))


def is_word(text):
    folded = text.translate(T2S)
    _TOKENIZER.check_initialized()
    return len(folded) > 1 and bool(_TOKENIZER.FREQ.get(folded))


def cuts_word(text, start, end):
    return any((left < start < right) or (left < end < right) for left, right in words(text))
