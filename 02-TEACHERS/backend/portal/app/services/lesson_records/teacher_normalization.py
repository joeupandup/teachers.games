"""Normalization for contextual Teachers.games checks."""
import unicodedata


_CONFUSABLES = str.maketrans(
    "аасԁеһіјӏорԛѕхуАВСЕНІЈКМОРЅТХΥΑΒΕΗΙΚΜΝΟΡΤΧ",
    "aacdehijlopqsxyABCEHIJKMOPSTXYABEHIKMNOPTX",
)


def fold(value):
    return unicodedata.normalize("NFKC", value).translate(_CONFUSABLES).lower().strip()
