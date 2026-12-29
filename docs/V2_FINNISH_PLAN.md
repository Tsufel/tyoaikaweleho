# Työaikaweleho v2.5 — Suomeksi (design plan)

> Status: **built, not released** (2026-12-29). Listed in [BACKLOG.md](BACKLOG.md).

## Goals / non-goals

**Goals**: Settings → Appearance → *Language*: English (default) or Suomi. All
app text, messages from Python, notifications and the tray menu follow it, and
so do dates, weekday and month names and durations.

**Non-goals**: other languages; translating what the user typed; the EAS sheet,
the Simple sheet and CSV column names (importing them back relies on those);
the changelog; error.log; the installer; the OCR DLC's own messages.

## Design

- `ui_prefs.language`: `"en"` | `"fi"`, default `"en"`.
- **The English text is the key.** `t('Add entry')`, `t('{n} shifts', {n})`.
  A missing translation shows the English, never a blank or a code. With
  English on nothing changes, so every existing test still holds.
- Plurals: `tn(n, 'one shift', '{n} shifts')`; both forms are keys.
- **Frontend**: `lib/i18n/index.ts` reads the language once, at load, from the
  page's address (`?lang=fi`, set by `webapp/app.py`), so text in module-level
  constants is right too. Changing it saves the pref and reloads the page; the
  timer lives in Python and doesn't notice. `<html lang>` follows.
  The catalogue is one file per area: `lib/i18n/fi/<area>.ts`.
- **Python**: `i18n.py` with `_()` and `ngettext`-style `_n()`, reading the
  language set at start and when the pref changes; catalogue in `i18n_fi.py`.
  Never called at import time. Stored data, ids, error codes and event names
  are never translated.
- A test collects every `t(`/`tn(`/`_(`/`_n(` text and fails when one has no
  Finnish, when a catalogue key is unused, or when `{placeholders}` differ.

## Words
| English | Finnish |
|---|---|
| shift | työvuoro / vuoro |
| job / shift type | työ / vuorotyyppi |
| break | tauko |
| pay rate | tuntipalkka |
| time off, holiday, sick leave | poissaolo, loma, sairausloma |
| flex day | saldovapaa |
| time balance | saldo |
| supplement | palkanlisä |
| timesheet | tuntilista |
| START / STOP / Pause / Resume | ALOITA / LOPETA / Tauko / Jatka |

Tone: plain and short, sinuttelu, sentence case. "Suomeksi" the app should read
as if it was written in Finnish, not translated.
