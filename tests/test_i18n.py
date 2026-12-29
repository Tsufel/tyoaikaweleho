"""The Finnish on the Python side: i18n.py, and that i18n_fi.py has every text
the code shows, no unused ones, and the same {placeholders}."""
import ast
import glob
import os
import re
from datetime import date

import pytest

import i18n
import i18n_fi
from i18n import N_, _, _n
from utils import format_duration
from webapp.results import describe, entry_row

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))

# While this is True the code isn't translated yet, and only what is there is
# checked. I18N_CHECK=python runs the whole check anyway.
PENDING = False
CHECKED = not PENDING or "python" in re.split(r"[ ,]+", os.environ.get("I18N_CHECK", ""))
complete = pytest.mark.skipif(not CHECKED, reason="Python isn't translated yet")

# made for other readers than the app's window: the exported files, the
# changelog, the separately shipped DLC
NOT_THE_APP = {"changelog.py", "image_ocr.py", "i18n.py", "i18n_fi.py", "version.py"}


# ── reading the code ─────────────────────────────────────────────────────────

def _sources():
    for folder in ("", "webapp", "services"):
        for path in sorted(glob.glob(os.path.join(ROOT, folder, "*.py"))):
            if os.path.basename(path) not in NOT_THE_APP:
                with open(path, encoding="utf-8") as f:
                    yield os.path.relpath(path, ROOT).replace("\\", "/"), f.read()


def _name(call: ast.Call) -> str:
    """"_" for _(…) and i18n._(…), "R.ok" for R.ok(…)."""
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
        return f.attr if f.value.id == "i18n" else f"{f.value.id}.{f.attr}"
    return ""


def _texts(node):
    """The texts an argument can be: "…", or "…" if x else "…"."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        a, b = _texts(node.body), _texts(node.orelse)
        return None if a is None or b is None else a + b
    return None


def collect(source: str, where: str = "?"):
    """(keys with where they are, problems) of one file."""
    keys, problems = {}, []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name, at = _name(node), f"{where}:{node.lineno}"
        if name not in ("_", "_n", "N_"):
            continue
        for arg in node.args[1:3] if name == "_n" else node.args[:1]:
            texts = _texts(arg)
            if texts is None:
                # _(SOME_CONSTANT), _(row["name"]): the text itself is in N_()
                if name == "_" and isinstance(arg, (ast.Name, ast.Attribute, ast.Subscript)):
                    continue
                problems.append(f"{at}: {name}() needs the text itself, not "
                                f"{ast.unparse(arg)[:60]}")
                continue
            for text in texts:
                keys.setdefault(text, at)
    return keys, problems


# what these show, by position and keyword; the rest of their arguments are ids
SHOWN = {
    "R.ok": {0: "message"}, "R.saved": {0: "message"}, "R.discarded": {0: "message"},
    "R.cancelled": {0: "message"}, "R.invalid": {1: "message"}, "R.error": {1: "message"},
    "error": {1: "message"}, "R.needs_confirm": {1: "title", 2: "message"},
    "opt": {1: "label"},
}


def _bare(node) -> str | None:
    """The English in an expression that isn't inside a _()."""
    if isinstance(node, ast.Call):
        return None
    if isinstance(node, ast.Constant):
        text = node.value if isinstance(node.value, str) else ""
        return text if re.search(r"[A-Za-z]{2}", text) else None
    if isinstance(node, ast.JoinedStr):
        for part in node.values:
            found = _bare(part.value if isinstance(part, ast.FormattedValue) else part)
            if found and not (isinstance(part, ast.FormattedValue)):
                return found
        return None
    if isinstance(node, ast.BinOp):
        return _bare(node.left) or _bare(node.right)
    if isinstance(node, ast.IfExp):
        return _bare(node.body) or _bare(node.orelse)
    if isinstance(node, ast.BoolOp):
        return next(filter(None, map(_bare, node.values)), None)
    return None


def untranslated(source: str, where: str = "?") -> list[str]:
    """Messages and button labels written straight into a result. What reaches
    them through a variable isn't seen."""
    out = []
    for node in ast.walk(ast.parse(source)):
        shown = SHOWN.get(_name(node)) if isinstance(node, ast.Call) else None
        if not shown:
            continue
        for arg in [a for i, a in enumerate(node.args) if i in shown] + \
                   [k.value for k in node.keywords if k.arg in shown.values()]:
            if text := _bare(arg):
                out.append(f"{where}:{arg.lineno}: {text[:60]!r} is not in _()")
    return out


def _placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", text))


def _keys():
    keys, problems = {}, []
    for where, source in _sources():
        found, bad = collect(source, where)
        keys = {**found, **keys}
        problems += bad
    return keys, problems


# ── the catalogue ────────────────────────────────────────────────────────────

def test_the_collector():
    keys, problems = collect('''
A = N_("From a constant")
_(A)
_(TABLE[key])
_("Plain {x}", x=1)
i18n._("Through the module")
_("One" if a else "Other")
_n(n, "one shift", "{n} shifts")
_(f"Built {x}")
_("Glued " + x)
_n(n, ONE, "many")
value, _ = pair
''')
    assert set(keys) == {"From a constant", "Plain {x}", "Through the module", "One",
                         "Other", "one shift", "{n} shifts", "many"}
    assert len(problems) == 3


def test_the_scan_for_untranslated_text():
    assert untranslated('R.ok("Saved.")') and untranslated('R.invalid("date", f"Bad {x}")')
    assert untranslated('opt("save", "Save")') and untranslated('R.ok(message="Hi there")')
    assert untranslated('R.needs_confirm("kind", _("T"), "Go " + x, [], default="a", cancel="b")')
    for fine in ('R.ok(_("Saved."))', 'R.ok(entry=row)', 'R.invalid("date", _("Bad"))',
                 'R.error("stale", str(exc))', 'opt(f"job_{i}", name)', 'opt("a", f"{x} – {y}")',
                 'R.ok(_("One") + "\\n\\n" + _("Two"))'):
        assert not untranslated(fine), fine


def test_texts_are_written_out():
    assert _keys()[1] == []


@complete
def test_every_text_has_finnish():
    keys = _keys()[0]
    assert sorted(f"{at}: {key!r}" for key, at in keys.items() if key not in i18n_fi.TEXTS) == []


@complete
def test_no_unused_finnish():
    assert sorted(set(i18n_fi.TEXTS) - set(_keys()[0])) == []


@complete
def test_messages_go_through_the_catalogue():
    assert [line for where, source in _sources() for line in untranslated(source, where)] == []


def test_placeholders_match():
    assert [key for key, text in i18n_fi.TEXTS.items()
            if _placeholders(key) != _placeholders(text)] == []


def test_no_empty_finnish():
    assert [key for key, text in i18n_fi.TEXTS.items() if not text.strip()] == []


def test_a_text_in_two_parts_has_one_finnish():
    seen = {}
    for part in i18n_fi.PARTS:
        for key, text in part.items():
            assert seen.setdefault(key, text) == text, key


def test_a_key_is_there_once():
    """A dict literal keeps only the last of two equal keys, silently."""
    with open(i18n_fi.__file__, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            assert [k for k in keys if keys.count(k) > 1] == []


# ── i18n.py ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def finnish(monkeypatch):
    monkeypatch.setitem(i18n.CATALOGUES, "fi", {
        "Added {name}.": "Lisätty: {name}.", "one shift": "1 vuoro",
        "{n} shifts": "{n} vuoroa", "Open##adjective": "Avoin"})
    i18n.set_language("fi")


def test_english():
    assert _("Added {name}.", name="Sales") == "Added Sales."
    assert (_n(1, "one shift", "{n} shifts"), _n(0, "one shift", "{n} shifts")) == \
        ("one shift", "0 shifts")
    assert _("Open##adjective") == "Open"
    assert N_("Open") == "Open"


def test_finnish(finnish):
    assert _("Added {name}.", name="Sales") == "Lisätty: Sales."
    assert (_n(1, "one shift", "{n} shifts"), _n(2, "one shift", "{n} shifts")) == \
        ("1 vuoro", "2 vuoroa")
    assert _n(1234, "one shift", "{n} shifts", n="1 234") == "1 234 vuoroa"
    assert _("Open##adjective") == "Avoin"
    assert _("Not there {x}", x=1) == "Not there 1"
    assert _("Not there##adjective") == "Not there"


def test_what_the_user_typed_is_left_alone():
    assert _("Added {name}.", name="{name} 100% {0} {") == "Added {name} 100% {0} {."
    assert _("50% {gone}", name="x") == "50% {gone}"
    assert _("{unfilled} %s") == "{unfilled} %s"


def test_unknown_language_is_english():
    for bad in ("sv", "", None):
        i18n.set_language("fi")
        i18n.set_language(bad)
        assert i18n.language() == "en" and not i18n.finnish()


def test_dates():
    d = date(2026, 1, 5)
    for fmt in ("%a %d %b %Y", "%B %Y", "%A", "%H:%M"):
        assert i18n.strftime(d, fmt) == d.strftime(fmt)
    assert (i18n.weekday_on(d), i18n.month_in(d)) == ("Monday", "January 2026")
    i18n.set_language("fi")
    assert i18n.strftime(d, "%a %d %b %Y") == "ma 5.1.2026"
    assert i18n.strftime(d, "%a %d %b") == "ma 5.1."
    assert i18n.strftime(d, "%A") == "maanantai"
    assert i18n.strftime(d, "%B %Y") == "tammikuu 2026"
    assert i18n.strftime(d, "%b %Y") == "tammi 2026"
    assert i18n.strftime(d, "%Y-%m-%d 100%%") == "2026-01-05 100%"
    assert (i18n.weekday_on(d), i18n.month_in(d)) == ("maanantaina", "tammikuussa 2026")


def test_rows_and_durations():
    entry = {"id": "a", "date": "2026-09-22", "job_shift": "Sales", "time_in": "09:00",
             "time_out": "17:00"}
    from storage import WorkEntry
    row = WorkEntry(**entry)
    assert describe(entry) == "on Tue 22 Sep, 09:00–17:00"
    assert entry_row(row)["display_date"] == "Tue 22 Sep 2026"
    assert format_duration(485) == "8h 05m"
    i18n.set_language("fi")
    assert describe(entry) == "ti 22.9., 09:00–17:00"
    assert entry_row(row)["display_date"] == "ti 22.9.2026"
    assert format_duration(485) == "8\u00a0h 05\u00a0min"


def test_chart_labels():
    from stats import _key_label
    d = date(2026, 1, 5)
    assert [_key_label(d, g) for g in ("day", "week", "month")] == \
        [("2026-01-05", "Mon 5"), ("2026-W02", "W2"), ("2026-01", "Jan 2026")]
    i18n.set_language("fi")
    assert [_key_label(d, g) for g in ("day", "week", "month")] == \
        [("2026-01-05", "ma 5."), ("2026-W02", "vk 2"), ("2026-01", "tammi 2026")]
