"""The app's language on the Python side. The English text is the key:
_("Shift saved.") gives the English, or the Finnish from i18n_fi.py. A text
with no Finnish shows in English.

The shell sets the language at start and when ui_prefs.language changes, and
restoring a backup does for its own message. So never call these at import
time: mark a module-level text with N_ and call _(THE_TEXT) where it is shown.
Stored data, ids, error codes, event names,
error.log and the exported files are never translated."""
import re
from datetime import date, datetime

import i18n_fi

LANGUAGES = ("en", "fi")
CATALOGUES = {"fi": i18n_fi.TEXTS}

NBSP = "\u00a0"
WEEKDAYS_FI = ("maanantai", "tiistai", "keskiviikko", "torstai", "perjantai",
               "lauantai", "sunnuntai")
WEEKDAYS_SHORT_FI = ("ma", "ti", "ke", "to", "pe", "la", "su")
MONTHS_FI = ("tammikuu", "helmikuu", "maaliskuu", "huhtikuu", "toukokuu", "kesäkuu",
             "heinäkuu", "elokuu", "syyskuu", "lokakuu", "marraskuu", "joulukuu")

_language = "en"

_PLACEHOLDER = re.compile(r"\{(\w+)\}")
# "Open##adjective" is the English "Open" with its own Finnish
_CONTEXT = re.compile(r"##.*$", re.S)


def set_language(language: str) -> None:
    """Anything but "fi" is English."""
    global _language
    _language = language if language in LANGUAGES else "en"


def language() -> str:
    return _language


def finnish() -> bool:
    """For what isn't a text: number formats, word order."""
    return _language == "fi"


def _look_up(key: str) -> str:
    text = CATALOGUES.get(_language, {}).get(key)
    return _CONTEXT.sub("", key) if text is None else text


def _fill(text: str, values: dict) -> str:
    """{name} → its value. Not str.format: braces in the values, or a name
    nobody gave, stay as they are."""
    if not values:
        return text
    return _PLACEHOLDER.sub(
        lambda m: str(values[m[1]]) if m[1] in values else m[0], text)


def _(text: str, /, **values) -> str:
    """The text in the app's language: _("Added {name}.", name=name)."""
    return _fill(_look_up(text), values)


def _n(n, one: str, other: str, /, **values) -> str:
    """The same by number: _n(n, "one shift", "{n} shifts"). {n} is filled
    in; pass n= for a formatted one."""
    return _fill(_look_up(one if n == 1 else other), {"n": n, **values})


def N_(text: str) -> str:
    """Marks a text for the catalogue without translating it yet, for
    module-level constants."""
    return text


def strftime(d: date, fmt: str) -> str:
    """d.strftime(fmt) in the app's language, as lib/time.ts does it:
    "%a %d %b %Y" is "Mon 05 Jan 2026", "ma 5.1.2026". Only for text the user
    reads, never for what is stored or exported."""
    if not finnish():
        return d.strftime(fmt)
    fmt = re.sub(r"%d %[bB] %Y", f"{d.day}.{d.month}.%Y", fmt)
    fmt = re.sub(r"%d %[bB]", f"{d.day}.{d.month}.", fmt)
    names = {"%a": WEEKDAYS_SHORT_FI[d.weekday()], "%A": WEEKDAYS_FI[d.weekday()],
             "%b": MONTHS_FI[d.month - 1][:-3], "%B": MONTHS_FI[d.month - 1]}
    return re.sub(r"%.", lambda m: names.get(m[0]) or d.strftime(m[0]), fmt)


def day_prefix(at: datetime, now: datetime) -> str:
    """The weekday in front of a time that isn't today, "Fri ", else nothing."""
    return "" if at.date() == now.date() else f"{strftime(at, '%a')} "


def weekday_on(d: date) -> str:
    """After "on": "Monday", "maanantaina"."""
    return f"{WEEKDAYS_FI[d.weekday()]}na" if finnish() else d.strftime("%A")


def month_in(d: date) -> str:
    """After "in": "January 2026", "tammikuussa 2026"."""
    return f"{MONTHS_FI[d.month - 1]}ssa {d.year}" if finnish() else d.strftime("%B %Y")
