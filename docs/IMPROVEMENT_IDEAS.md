# Improvement ideas (open)

These ideas from the go-crazy sweep (`docs/IMPROVEMENT_PLAN.md`, catalogue #1–#126) have not shipped yet.
Each one was checked against the code on `feat/go-crazy-improvements` (Nov 2026).
The numbers match the catalogue.
File:line references were correct when this was written, but they will drift.

Two ideas that were thought to be open turned out to be done already:
- **#9** puts elapsed time in the window title (`webapp/app.py` `title_for` / `title_loop`).
- **#121** shows a weekly recap toast (`frontend/src/views/recap/`).

Done since this was written and taken off the list: **#17** (pause) in 2.2.0; **#27**, **#33**, **#40**, **#76**, **#79**,
**#80**, **#94** and **#111** in the round after 2.2.0 (see `docs/BACKLOG.md`).

Sizes: **S** is under an hour, **M** is a few hours, **L** is a day or more or needs design.

## Quick wins (S)

| # | Idea | Status | What's left |
|---|------|--------|-------------|
| 16 | Remove dead `WorkTimer` helpers | open | Nothing calls `elapsed_str`, `elapsed_seconds` or `start_time_str` (timer.py:79-90, 100-103). Only five tests use them (tests/test_timer.py:68-92). Delete the helpers and those tests, and drop any import this leaves unused. |
| 60 | Topbar during boot failure/loading | open | The view picker, month nav, settings and their shortcuts all stay active while `phase !== 'ready'`. The error card offers only "Try again". Hide those controls, guard the commands, and add "Open data folder" and "Copy details" to the error card. |
| 83 | Mock `get_stats` parity | open | The mock differs from `stats.py` in three ways. It treats an entry as open only when time_out is missing, where stats.py checks both times. It has no tie-break for the longest shift. It has no secondary sort by name in by_shift. Fix all three in mock.ts and add vitest cases. |
| 95 | Stats / pet_stats test gaps | partial | The test for the longest-shift tie-break passes trivially. Nothing covers the by_shift name tie-break, a missing time_in, pay_rate 0, the W53/W01 week boundary, or an overnight shift on the last day. There are no direct `pet_stats` tests of the window edges (today-55, today-56, today, tomorrow). |
| 110 | run.bat / build.bat hygiene | open | Reinstall deps when requirements.txt changes, using a hash stamp. Add a `dev.bat` that runs with a scratch `WELEHO_DATA_DIR`. Have build.bat write the installer `.sha256`, like CI does. Stop build.bat from regenerating the tracked `icon.ico` on every build. |

## Medium (M)

| # | Idea | Status | What's left |
|---|------|--------|-------------|
| 49 | "Exporter" achievement + pet reaction on export | open | The app records no export events, has no export achievement, and the pet doesn't react to exports. Best done together with #96, which adds the event counter. |
| 126 | Seasonal touches | partial | The Konami egg, the holiday greeting and the pet's season lines are done. Still to do: Christmas snow, Vappu and Juhannus accents, a `ui_prefs.seasonal` opt-out, and respecting reduced motion. |

## Large (L)

| # | Idea | Status | What's left |
|---|------|--------|-------------|
| 32 | Multi-select + bulk delete with one undo | open | Today only one row can be selected. This needs a selection set (Ctrl/Shift+click, Shift+arrows, Ctrl+A), a selection bar, a one-save `delete_entries` / `restore_entries` on the backend, and one toast "Deleted N shifts" with Undo. |
| 96 | Tool achievements via an add-only event counter | open | Add an add-only `events` key in data.json ({name: {count, first_on}}) with a sanitising reader and merge-on-write. Bump it on export, OCR and import. Add the first_export, first_ocr and first_import achievements. This is the only idea that touches stored data, so it needs storage robustness tests. It unblocks #49. |

## Suggested order

1. Batch the S items into one PR, mostly small and test-only: #16, #83, #95, then #60.
2. #110, the developer-safety item.
3. #32 (bulk delete), which can follow how `undo_import` removes many in one save.
4. #96, then #49 on top of it, and the rest of #126 as a fun follow-up.
