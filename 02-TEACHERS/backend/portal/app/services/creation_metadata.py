"""Age selectors with compatibility for retained free-text age levels."""
from ..i18n import t
import re

CLASSROOM_MODES = ("Whole Class (One Player)", "Teams", "Hybrid Movement")
_RANGE = re.compile(r"^(\d{1,3})–(\d{1,3}) years$")


def age_fields(age_band):
    match = _RANGE.fullmatch(age_band or "")
    if match and 0 <= int(match[1]) <= int(match[2]) <= 150:
        return {"age_min": match[1], "age_max": match[2], "legacy_age_band": ""}
    return {"age_min": "", "age_max": "", "legacy_age_band": age_band or ""}


def read_age_band(form, errors, previous=""):
    if "age_min" not in form and "age_max" not in form:
        # Older clients may still submit free-text age levels. Omission during
        # a metadata update must not erase a retained value.
        return (form.get("age_band", previous) or "").strip()[:120]
    minimum = (form.get("age_min") or "").strip()
    maximum = (form.get("age_max") or "").strip()
    if not minimum and not maximum:
        return previous if age_fields(previous)["legacy_age_band"] else ""
    if (not re.fullmatch(r"[0-9]{1,3}", minimum)
            or not re.fullmatch(r"[0-9]{1,3}", maximum)
            or not 0 <= int(minimum) <= int(maximum) <= 150):
        errors.append(t('val.ageRange'))
        return previous
    return f"{int(minimum)}–{int(maximum)} years"
