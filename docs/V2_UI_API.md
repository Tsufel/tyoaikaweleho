# Työaikaweleho v2 — Python ⇄ JS API contract

Source of truth for the interface between `webapp/api.py` (exposed to the page
as `window.pywebview.api`) and the Svelte frontend. The TypeScript mirror is
`frontend/src/lib/api/types.ts`; **change both together**.

Behavioural reference: the v1.3 customtkinter `ui/` package, removed from the
tree at the 2.0.0 cutover and kept on branch `legacy-ctk` (tag `v1.3.0`).
Every rule there is preserved; where this document names a `ui/…` function,
the new flow must behave the same.

---

## 1. Conventions

- **Calling.** pywebview maps JS arguments positionally onto the Python
  method. Every method below lists its positional parameters; trailing
  optional ones may be omitted (`undefined` → Python default). Calls return a
  Promise. JS must wait for the `pywebviewready` window event before the first
  call (`lib/api/index.ts` handles this; in a plain browser it uses
  `lib/api/mock.ts`).
- **Threads.** js_api calls run on pywebview worker threads. The controller
  holds one `RLock` around every storage/timer/session access, so calls are
  serialised; a slow call (file dialog, network) never holds the lock while
  waiting on the user or the network.
- **Never throws.** Every method is wrapped by `@_guarded`: an unexpected
  exception is written to `error.log` (`storage.append_error_log`) and
  returned as `{ok:false, status:'error', error:{code:'internal', …}}`.
  The frontend shows "Something went wrong … Your saved shifts are not
  affected. The details were written to: {error_log}" plus a pointer to
  Settings → Your data → Error log → Save a copy (one box at a time).
- **Dates/times.** Dates are ISO `YYYY-MM-DD`; clock times are `HH:MM` (24 h);
  datetimes are local-naive ISO `YYYY-MM-DDTHH:MM:SS`; `*_epoch_ms` are Unix
  ms. Durations are integer **minutes** unless the name says otherwise.
  Money is a float in € (`earnings`); format in JS as `€{x.toFixed(2)}`.
- **Display strings** that v1.3 produced with `strftime` (`display_date`,
  month `label`, confirm messages) are produced by Python in English so the
  wording stays identical.

## 2. Result envelope

Every mutating / flow method returns:

```ts
{ ok: boolean, status: Status, message?: string, ...payload }
```

| status | ok | meaning |
|---|---|---|
| `ok` | true | done (generic success / read) |
| `saved` | true | an entry or settings were written |
| `discarded` | true | a running shift was dropped on purpose (too short or user chose discard) |
| `cancelled` | true | user backed out (file dialog closed, chose Cancel/Keep running); nothing changed |
| `needs_confirm` | false | Python needs an answer — see `confirm` |
| `invalid` | false | input rejected; `field` + `message` say what (nothing written) |
| `error` | false | could not complete; `error:{code,message,detail?}`; state is unchanged unless the flow says otherwise |

`message` is a short user-facing note for the status line/toast when present
(e.g. `"Shift under a minute — not saved"`). `error` results also repeat
`error.message` as the top-level `message`.

### Error codes
`save_failed` (OSError writing data.json — locked/AV/etc.), `not_found`,
`recovery_pending`, `already_running`, `not_running`, `clock_behind` (STOP
or pause while the PC's clock is a minute or more before the shift's start:
nothing is saved or paused and the timer stays on), `stale`
(confirm token no longer matches), `file_locked` (export target open in
Excel), `dlc_unavailable`, `dlc_failed`, `network`, `not_frozen`
(update from source), `update_failed`, `ocr_failed`, `internal`.

## 3. Confirm protocol (blocking modals → async)

When a flow needs a decision, Python returns

```ts
{ ok:false, status:'needs_confirm', confirm: ConfirmRequest }
ConfirmRequest = { kind, title, message, options:[{id,label,variant?}],
                   default, cancel, icon:'question'|'warning', token?, details? }
```

The frontend shows a glass modal (generic `ConfirmModal`, or a renderer
registered for that `kind`), then **re-calls the same method with the same
arguments plus `confirm` = the list of all answers so far**, appending
`{kind, choice, token?}` (choice = one of `options[].id`). Escape / closing the
modal answers with `cancel`. Answers accumulate: a chain such as
`over_24h → discard_shift` is re-called with both answers. Python processes the
answers it recognises and ignores the rest; if a `token` no longer matches
current state (e.g. a different shift is now running) it returns
`error/stale` and the frontend re-reads state.

`lib/api/flow.ts` (foundation) provides `runFlow(call)` which loops
`needs_confirm` → `confirm()` → re-call and resolves with the final result.

### Confirm kinds

| kind | asked by | options (id) | default / cancel |
|---|---|---|---|
| `stop_shift` | `timer_stop` source `shortcut` (F5) | `stop` "Yes", `keep` "No" | `stop` / `keep`; icon warning when >14 h |
| `long_shift` | `timer_stop` source `button` or `tray`, elapsed >14 h and <24 h | `stop`, `keep` | `stop` / `keep` |
| `over_24h` | `timer_stop` any source, elapsed ≥24 h | `save` "Save until HH:MM", `discard` (danger), `keep` "Keep running" ("Keep paused" while paused) | `keep` / `keep` |
| `discard_shift` | after `over_24h=discard`; `recovery_resolve('discard')`; `timer_discard` | `discard` (danger), `cancel` | `cancel` / `cancel` |
| `start_ahead` | `timer_start` mode `at`, picked time 0–6 h ahead of now | `now` "Start now (HH:MM)", `earlier` "From yesterday/today HH:MM", `cancel` | `now` / `cancel` |
| `start_backdate` | `timer_start` mode `at`, resolved start ≥6 h behind now (not asked after `start_ahead`); `timer_adjust` moving the start earlier to ≥6 h behind (token = old `start_iso`, only `earlier` and `cancel` "Keep HH:MM", default `cancel`) | `now` "Start now (HH:MM)", `earlier` "From yesterday/today HH:MM", `cancel` | `now` / `cancel`; icon warning |
| `long_entry` | `save_entry`, `update_entry_field`, `recovery_resolve('save')`, `timer_stop_at` when result >14 h (recovery / stop at: token = session `start_iso`) | `save` "Save anyway", `cancel` | `save` / `cancel` |
| `overlap` | `save_entry`, `update_entry_field` when the result overlaps a saved entry it didn't overlap before (after `long_entry`) | `save` "Save anyway", `cancel` "Go back" | `cancel` / `cancel`; icon warning; `details.overlaps` = count |
| `delete_entry` | `delete_entry` | `delete` (danger), `cancel` | `cancel` / `cancel` |
| `close_running` | `close_app` while a shift runs | `stop_close` "Stop, save & close", `close` "Close anyway", `cancel` "Stay open" | `stop_close` / `cancel` |
| `remove_dlc` | `dlc_remove` | `remove` (danger), `cancel` | `cancel` / `cancel` |
| `restore_backup` | `restore_backup` | `restore` "Restore" (danger), `cancel` | `cancel` / `cancel`; icon warning |
| `rename_shift` | `rename_job_shift` when saved entries have the old name | `everywhere` "Rename everywhere", `list` "Only in the list" (not offered for a hidden shift, whose `everywhere` reads "Rename"), `cancel` | `everywhere` / `cancel` |

Messages are the v1.3 texts (see `ui/timer_panel.py`, `ui/dialogs.py`,
`ui/main_window.py`). `details` carries machine values for custom renderers:
`{start_iso, elapsed_minutes, capped_end?, time_in?, time_out?, overnight?, overlaps?}`;
`restore_backup` sends `{name, entries, current_entries (null when data.json
can't be read), saved_at}` instead.

Two shifts overlap when their spans share more than an instant (touching
end-to-start doesn't count; overnight shifts run into the next day; open
entries never overlap). The `overlap` message lists at most 3 of them
("• Support on Wed 23 Sep, 09:00–17:00", then "• and N more").

## 4. Running-shift data safety (invariants)

The current shift must never be lost:

1. `timer_start` writes `session.json` **before** returning `ok`.
2. `session.json` is removed only after the entry is safely in data.json, or
   after an explicit discard (too-short, `discard` choices).
3. A failed save (`save_failed`) restarts the timer with the **same start,
   job and pauses** and leaves `session.json`; result is `error/save_failed`,
   the timer payload shows it running (or paused, as it was), and the user can
   press STOP again. Damaged `pauses` in `session.json` are dropped pair by
   pair; they never cost the shift.
4. "Close anyway" leaves `session.json`; next launch offers recovery.
5. While recovery is pending, `timer_start` returns `error/recovery_pending`
   (a `session.json` naming an entry that was already saved doesn't count:
   `recovery_pending` is false and START works);
   recovery is re-offered until saved, resumed or discarded (a failed save
   keeps it pending).
6. `install_update` saves window placement first; the session file is left
   alone (it is recovered after the update relaunch).
7. All writes go through `storage._save_raw` (atomic + `.bak` + daily
   snapshot). `WELEHO_DATA_DIR`, when set, redirects data.json, shifts.txt,
   error.log, backups and session.json (dev/test/smoke runs).

## 5. Methods

`R<X>` = envelope plus fields `X`. `T` = `TimerState`, `E` = `EntryRow`.

### App / lifecycle
| method | params | returns |
|---|---|---|
| `bootstrap()` | — | `R<{data: Bootstrap}>` (§7). Also records `last_seen_version` (after computing `changelog`; only when it changed, so a normal launch writes nothing). |
| `frontend_ready()` | — | `R<{}>`. Shows the hidden window (restores placement/maximised). Watchdog shows it anyway after 6 s. |
| `set_close_guard(enabled)` | `boolean` | `R<{}>`. `true` once the page handles `close:requested`; while `false` the native close just closes (session stays → recovery). |
| `close_ack()` | — | `R<{}>`. The page got `close:requested`: sent first for every one, also while a question or dialog is open. X or the tray menu's Quit pressed 10 s or more after a request that got none closes without asking the page (§6.8). |
| `open_window()` | — | `R<{}>`. Shows the window, hidden or minimised, and brings it to the front: for a question after Quit in the tray menu. |
| `close_app(confirm?)` | `ConfirmAnswer[]` | see §6.8. On success the window is destroyed (Promise may never resolve). |
| `set_theme(appearance, dark)` | `'System'\|'Light'\|'Dark'`, `boolean` (effective) | `R<{}>`. Live preview: native title-bar dark mode/caption colour only; persisted only via `save_settings`. |
| `log_client_error(message, stack?)` | `string`, `string` | `R<{}>`. Appends to error.log. |
| `open_shifts_file()` | — | `R<{}>`. `os.startfile(shifts.txt)` (creates it with defaults first). |

### Timer
| method | params | returns |
|---|---|---|
| `get_timer()` | — | `R<{timer: T}>` |
| `timer_start(mode, time?, job_shift?, confirm?)` | `'now'\|'at'`, `HH:MM` (for `at`), `string`, answers | `R<{timer: T}>` status `ok` / `cancelled` / `needs_confirm(start_ahead\|start_backdate)` / `error(already_running\|recovery_pending)` / `invalid(field:'time')` |
| `timer_stop(source, confirm?)` | `'button'\|'shortcut'\|'close'` (and `'tray'`, from Python only), answers | `R<{timer: T, entry?: E, overlap_warning?, rounded?, clock_change?, ended_at_pause?: true}>` §6.1 |
| `timer_pause()` | — | `R<{timer: T}>` status `ok` (already paused: nothing changes) / `error(not_running\|save_failed\|clock_behind)` §6.1a |
| `timer_resume()` | — | `R<{timer: T}>` status `ok` (not paused: nothing changes) / `error(not_running\|save_failed)` §6.1a |
| `timer_discard(confirm?)` | answers | `R<{timer: T}>` needs `discard_shift`; → `discarded`; idle → `error(not_running)` |
| `get_recovery()` | — | `R<{timer: T, recovery: Recovery\|null, data_recovery: DataRecovery\|null}>`. Read-only re-check for §6.3 (the Review link, `recovery_pending`); unlike `bootstrap` it writes nothing. `data_recovery` is a data.json repair since bootstrap, handed over once. |
| `timer_stop_at(end, confirm?)` | `HH:MM`, answers | `R<{timer: T, entry?: E, overlap_warning?, rounded?, clock_change?}>` §6.3a |
| `timer_adjust(start_iso, time?, job_shift?, confirm?)` | running `start_iso`, `HH:MM`, `string`, answers | `R<{timer: T}>` §6.3a |
| `recovery_resolve(action, end?, confirm?)` | `'resume'\|'save'\|'discard'`, `HH:MM`, answers | `R<{timer: T, entry?: E, recovery: Recovery\|null, overlap_warning?, rounded?, clock_change?}>` §6.3 |

### Entries
| method | params | returns |
|---|---|---|
| `list_month(year, month)` | ints (month 1–12) | `R<{data: MonthData}>` (§9) |
| `save_entry(draft, confirm?)` | `EntryDraft` (id absent = add), answers | `R<{entry: E, token, before: WorkEntry\|null}>` §6.5 |
| `update_entry_field(id, field, value, confirm?)` | `string`, `'time_in'\|'time_out'`, raw text, answers | `R<{entry?: E, unchanged?: true, token?, before?: WorkEntry}>` §6.4 |
| `delete_entry(id, confirm?)` | `string`, answers | `R<{deleted: WorkEntry, description: string}>` §6.6 |
| `restore_entry(entry)` | `WorkEntry` (from `deleted`) | `R<{entry: E}>` status `saved` / `error(save_failed)` |
| `revert_entry(entry, token)` | `WorkEntry` (a save's `before`), `string` (that save's `token`) | `R<{entry: E, description}>` status `saved` / `error(stale\|not_found\|save_failed)` §6.6 |
| `get_entry(id)` | `string` | `R<{entry: E}>` / `error(not_found)` |

### Shifts & settings
| method | params | returns |
|---|---|---|
| `get_settings()` | — | `R<{settings: Settings, shifts: string[]}>` |
| `save_settings(draft)` | `SettingsDraft` | `R<{settings: Settings, shifts: string[]}>` §6.9 |
| `add_job_shift(name)` | `string` | `R<{added: boolean, shifts: string[]}>`; `added:false` + message `"'X' is already in the shift list."` when present (case-insensitive); `invalid` when blank. A hidden name is shown again. `added:true` emits `data:changed {reason:'shifts'}` |
| `get_job_shifts()` | — | `ok{all: JobShift[], shifts: string[]}` (§8), for Settings → Job shifts. Read-only |
| `rename_job_shift(name, new_name, confirm?)` | `string`, `string`, answers | needs `rename_shift` when entries have the old name; then `saved{all, shifts}` §6.9a. `ok` when nothing changes; `invalid(field:'new_name')` when blank, over 100 characters or with control characters; `error(not_found)` when `name` isn't in the list any more; `error(stale)` when the entries changed while asking; `error(save_failed)` |
| `set_job_shift_hidden(name, hidden)` | `string`, `boolean` | `saved{all, shifts}` / `ok` (already so) / `invalid(field:'name')` for the last visible shift / `error(not_found\|save_failed)` §6.9a |
| `set_default_job_shift(name)` | `string` | `saved{all, shifts}` / `error(not_found)` for a name that isn't visible / `error(save_failed)`. Only for Undo of hiding the default; the Settings form saves its own with `save_settings` |
| `reorder_job_shifts(names)` | `string[]`: every visible name, in the new order | `saved{all, shifts}` / `invalid(field:'names')` when they aren't exactly the visible ones / `error(save_failed)` |
| `save_ui_prefs(prefs)` | `Partial<UiPrefs>` | `R<{settings: Settings}>` — instant toggles (Lulz/Lulz sound/Reduce effects/Liquid glass/UI zoom/language) that do not go through the Settings Save button |
| `set_autostart(on)` | `boolean` | `saved{settings: Settings}` / `invalid(field:'autostart')` / `error(save_failed)` (only the installed app can be started with Windows). Written at once, not with the Settings Save button: Windows keeps it, data.json doesn't |

### Time off & time balance
| method | params | returns |
|---|---|---|
| `list_absences()` | — | `ok{absences: AbsenceRow[]}` (§8), by date. Read-only |
| `save_absence(draft)` | `AbsenceDraft` (id absent = add) | `saved{absence: AbsenceRow, absences: AbsenceRow[]}` / `invalid(field: from\|to\|kind\|note)` / `error(not_found\|save_failed)` §6.9b |
| `delete_absence(id)` | `string` | `ok{deleted: Absence, absences}`, no question / `error(not_found\|save_failed)` §6.9b |
| `restore_absence(absence)` | a `deleted` from `delete_absence` | `saved{absence, absences}` with the same id / `invalid(field:'from')` when its days have been taken since / `invalid(field:'absence')` when it isn't one / `error(save_failed)` |
| `get_balance()` | — | `ok{data: BalanceData}` (§10.4), also while the balance is off. Read-only |

### Your data (Settings → Your data)
| method | params | returns |
|---|---|---|
| `open_data_folder()` | — | `R`: Explorer on the data folder (`bootstrap.data_dir`); `error(internal)` when it can't open |
| `list_backups()` | — | `R<{backups: BackupInfo[], data_dir, backups_dir}>`, newest first. Read-only |
| `backup_now()` | — | `saved{backup, backups}` (copy at `backups/manual-<YYYYMMDD-HHMMSS>.json`, never pruned) / `ok{backup: null}` + message when nothing is saved yet / `error(save_failed)` |
| `restore_backup(name, confirm?)` | a `name` from `list_backups`, answers | needs `restore_backup`; then `saved{restored, safety_copy, settings, shifts, timer, backups}` (the message is in the restored language) and emits `data:changed {reason:'restore_backup'}` + `timer:changed`. `invalid(field:'name')` for a name not in the list or a copy that doesn't read as app data; `error(stale)` when the copy changed while asking; `error(save_failed)` (nothing changed) when a write fails |
| `get_error_log_info()` | — | `R<{path, exists, size, entries, last_at}>` for `error.log` in the data folder: bytes on disk, how many errors it holds (one per `--- <ISO time>` header) and when the newest was written (or `null`). Read-only |
| `save_error_log()` | — | Native save dialog (initial `Weleho error log <YYYY-MM-DD>.txt`, `.txt` added when missing). Writes a header (app version and build, Windows, WebView2 version, entry count) then the log, or `No errors have been logged.`, UTF-8 with CRLF so Notepad shows it right. `saved{path, exists, size, entries, last_at}` / `cancelled` / `error(save_failed)`. `error.log` itself is left alone |
| `reveal_error_log(copy?)` | `boolean` | Explorer with `error.log` selected (the data folder when there is none yet). With `copy: true`, the file `save_error_log` last saved this session instead: `error(not_found)` when none was saved. `error(internal)` when Explorer can't open |

`BackupInfo = {name, kind, saved_at, size, ok, entries, last_entry_date}`.
`kind`: `bak` (`data.json.bak`, the previous save), `daily`
(`data-YYYY-MM-DD.json`), `manual`, `pre-import`, `pre-restore` or
`pre-update` (`pre-update-vX-to-vY/data.json`). Only copies the app made are
listed, restored from or pruned; anything else in `backups/` is left alone.
Rows with `ok:false` (unreadable) are listed but can't be restored.

Restore order: the backup is read and checked with the normal loader; the
current `data.json` is copied to `backups/pre-restore-<ts>.json` (never
pruned; if that copy fails nothing is replaced); then the backup is written
with the usual atomic save. A running shift lives in `session.json`, so it
keeps running and is saved into the restored data when stopped. The frontend
applies the returned settings and goes back to the main view.

Daily snapshots keep the newest 14 days, plus the newest per ISO week for 8
weeks and per month for 12 months. `pre-import-*` and `pre-update-*` keep
their own pruning; `manual-*` and `pre-restore-*` are never pruned.

### Stats
| method | params | returns |
|---|---|---|
| `get_stats(start_iso, end_iso, granularity)` | dates inclusive, `'day'\|'week'\|'month'` | `R<{data: StatsData}>` (§10) / `invalid(field:'range')` when end < start or > 3700 days |
| `get_stats_span()` | — | `R<{first: IsoDate\|null, last: IsoDate\|null}>`: earliest and latest stored entry date, open ones included; both null with no entries. Read-only; feeds the Stats "All time" range |

### Achievements
| method | params | returns |
|---|---|---|
| `get_achievements()` | — | `R<{items: Achievement[], newly: string[], first_run: boolean}>` (§10.1). Read-only |
| `ack_achievements(ids)` | `string[]` of catalogue ids | `R<{}>`; stores the met ones (unmet ids are skipped; `[]` still ends the first run); `invalid(field:'ids')` for anything else; `save_failed` |
| `get_pet_stats()` | — | `R<{lifetime_minutes, days: {IsoDate: minutes}, off: IsoDate[], first_shift: IsoDate|null}>` (§10.2). Read-only |
| `get_records()` | — | `R<RecordsData>` (§10.3): personal records for the Hall of fame. Read-only |

### Import / export / OCR
| method | params | returns |
|---|---|---|
| `export_month(year, month)` | ints | Native save dialog (initial `Hours {Month YYYY}.xlsx`, `.xlsx`). `cancelled` / `saved{path}` / `error(file_locked\|internal)` with v1.3 messages. Uses stored format / include-pay / pay rate. A shift whose stored times or date can't be read doesn't stop the export: it's in the file as text and counts as 0 hours, and `message` ends with a paragraph naming the dates ("Could not read the times on 5.3.2026. …"), so show `message`. That paragraph also names shifts with no end time (ten dates at most) and says when a shift started in that month is still open in the timer, which the file goes without. |
| `export_range(start, end, kind)` | `IsoDate`, `IsoDate`, `'xlsx'\|'csv'` | Export a date range (inclusive). A bad range (end before start, over ~10 years) or kind gives `invalid(field:'range'\|'kind')` without a dialog. Otherwise a native save dialog (initial `Hours 1.1.–31.12.2026.csv`, or `Hours 1.12.2025–31.1.2026.xlsx` across a year; the extension is added when missing). `cancelled` / `saved{path}` / `error(file_locked\|internal)`. `xlsx` is the Simple sheet for the range (stored include-pay and rate). `csv` is `Date;Shift;Start;End[;Break];Hours[;Earnings][;Note];Minutes` (supplements included in Earnings; Break and Note only when some shift has one) with `;` separators, decimal comma (`7,50`, or four decimals when two aren't exact: `7,3333`), dates as `2.3.2026`, UTF-8 with BOM and CRLF, so Finnish Excel opens it in columns; a shift with no end has no hours, earnings or minutes. Earnings add up to the app's total to the cent. Unreadable times, shifts with no end and the timer as for `export_month`. **Show in folder** (`reveal_export`) finds it too. |
| `reveal_export()` | — | Opens Explorer with the last file `export_month` saved this session selected (its folder if the file is gone). `ok` / `error(not_found)` (nothing exported yet, or the folder is gone) / `error(internal)`. The export toast's **Show in folder** calls it. |
| `import_excel()` | — | Native multi-open dialog (`*.xlsx *.xlsm`; openpyxl can't read `.xls`, which gets an error line saying to save it as `.xlsx`). `cancelled` / `ok{imported, skipped, files, errors: string[], notes: string[], undo: string\|null, months: string[]}`. Lines name the file by its base name. `notes` says why a file gave nothing (no dated rows, or dates with unreadable start times), and names the rows (ten at most) left out for an unreadable start or imported without an end that can't be read. `undo` is the token for `undo_import` (null when nothing was added) and `months` the months that got shifts (`"2026-12"`, sorted). The layout (with or without a shift column) comes from the heading above column B, or without one from what most rows look like. Column A takes date cells, the Full export's own `Mon 02 Mar 2026` text or a typed date with a year; times take time cells, day fractions, `9:30`, `9.30` and `930`; anything that isn't a valid time is skipped, never clamped. A break is a number of minutes, a time cell, or text like `30 min`, `1h 30min`, `1:30` and `0:30:00`; a break that can't be read, or isn't shorter than its shift, is imported as none and `notes` names the rows. Each file's new rows are written in one save, after a copy to `backups/pre-import-<timestamp>.json` (newest 5 kept); a failed copy skips that file into `errors`. |
| `undo_import(token)` | `undo` of `import_excel` or `ocr_save` | Removes the shifts the latest import of this run added, in one save. `saved{removed, kept}` with a message, `kept` being shifts edited since, which stay; emits `data:changed {reason:'restore'}`. `error(stale)` for an older or used token, or when none of its shifts are left as imported; `error(save_failed)` (the token still works). |
| `ocr_pick_and_extract()` | — | Native multi-open dialog (images). `cancelled` / `error(dlc_unavailable)` / `error(ocr_failed, errors)` when nothing extracted and errors / `ok{candidates: OcrCandidate[], errors}` (empty `candidates` → "No entries found"). `job_shift` is the longest of the user's own visible shifts that stands in the line, else what the add-on read (it only knows a fixed list of names, else the default shift). |
| `ocr_save(rows)` | `OcrRow[]` (checked rows only, trimmed) | `R<{imported, skipped, invalid_skipped, undo, months}>` status `saved` / `error(save_failed)`; `undo` and `months` as in `import_excel`. Rows missing date or time_in are skipped and counted in `invalid_skipped` (v1.3 "Rows skipped" warning). |

### Updates & DLC
| method | params | returns |
|---|---|---|
| `check_updates()` | — | Manual check. `ok{app: {current, latest, available}, dlc: {current, latest, available}\|null}` / `error(network)`. If an app update is found Python also remembers its URLs and emits `update:available`. |
| `open_download_page()` | — | Opens the GitHub releases page (fixed URL from `version.GITHUB_REPO`) in the default browser: the manual way out when a check or update fails. `ok` / `error(internal)`. |
| `install_update()` | — | Uses the URLs Python remembered (JS never passes URLs). `error(not_frozen)` from source; otherwise emits `update:installing`, copies data.json, shifts.txt and session.json to `backups/pre-update-v<cur>-to-v<new>/` (newest 3 kept; a failed copy is `error(update_failed)` and nothing is installed), downloads/verifies off-lock; on success the installer closes the app (Promise never resolves); on failure `error(update_failed, message)`. |
| `get_dlc_status()` | — | `R<{dlc: DlcStatus}>` |
| `dlc_install()` | — | Blocks until done. `ok{verified, dlc}` (module reloaded without restart when compatible; `verified` is always true, as a DLC without a published SHA-256 isn't installed) / `error(dlc_failed, message)`, also when run from source. Emits `dlc:status`. |
| `dlc_remove(confirm?)` | answers | `needs_confirm(remove_dlc)` → `ok{dlc}` / `error(dlc_failed)` (from source at once, without asking). Emits `dlc:status`. |

## 6. Flows

### 6.1 Timer stop — `timer_stop(source, confirm)`
Order of checks (port of `TimerPanel.stop` / `toggle`):

1. Not running → `ok` (nothing to do). The PC's clock a minute or more before the
   start (someone set it back) → `error(clock_behind)`, whatever the source: the
   message names both times, and the timer, its pauses and session.json stay.
2. `source==='shortcut'` and no `stop_shift` answer → `needs_confirm(stop_shift)`
   ("Stop the shift started at HH:MM (Xh YYm ago) and save it?"; icon warning
   if >14 h). `keep` → `cancelled`. `stop` → continue **without** step 5.
3. Elapsed < 60 s → stop, clear session → `discarded`, message
   `"Shift under a minute — not saved"`.
4. Elapsed ≥ 24 h → `needs_confirm(over_24h)` (capped end = start + 8 h,
   `details.capped_end`).
   - `keep` → `cancelled`. While the shift is paused, this question and the
     one in step 5 say "was paused after Xh YYm" and "Keep paused" instead.
   - `discard` → `needs_confirm(discard_shift)`; `discard` → clear session →
     `discarded`, message `"Shift discarded"`; `cancel` → `cancelled`.
   - `save` → time_out = capped end; go to 6.
5. `source` `button` or `tray` and elapsed > 14 h → `needs_confirm(long_shift)`;
   `keep` → `cancelled`. (`close` and confirmed `shortcut` skip this.)
6. Stop, build entry, `storage.save_entry`.
   - OSError → restart timer with same start/job/pauses (session kept) →
     `error(save_failed)` with message "The shift could not be saved and is
     still running. … Close any program that may be locking data.json and
     press STOP again." `timer.running === true`.
   - OK → clear session → `saved{entry, timer, overlap_warning?}`. Frontend
     switches to the entry's month and selects it. `overlap_warning` (set when
     the saved shift overlaps another entry; never asked, the shift is already
     over) turns the "Shift saved" toast into a 12 s warning that appends it.
   - Round shift times (`Settings.rounding`, off by default): every timer
     save — STOP, F5, close, `timer_stop_at` and `recovery_resolve('save')` —
     goes through `utils.round_shift` after the confirms and before the save,
     so the 14 h / 24 h limits are judged on the real elapsed time and the
     overlap check uses the rounded times. The length is rounded to a whole
     step (up / down / nearest, half a step going up); the start snaps to the
     nearest step, or the step before when that would pass midnight, so the
     date never changes. A rounded length of 0 or a whole day, an already
     round shift, or an unreadable setting saves the exact times. When the
     times changed the result adds `rounded: {before: WorkEntry, token}`
     (`before` = the exact shift under the same id): the toast appends
     "Rounded from 09:07–16:41", stays at least 10 s, and its **Keep exact**
     (or Ctrl+Z) calls `revert_entry(before, token)` — `stale` / `not_found`
     as for Undo (§6.6). Manual saves, edits, imports and undo are never
     rounded. `rounded` can also come with the times unchanged, when only the
     break was rounded (§6.1a).

`token` for 1–5 (and `close_running`) = `start_iso@press_iso`: the running
start plus the moment STOP (or close) was pressed. Answers echo it back, so
the elapsed time, the limits and the saved end all go by the press minute,
not the moment the question was answered. An answer whose token is the plain
`start_iso` (older callers) is still accepted and stops at "now"; a token
naming another start, or a press time outside start…now, → `error(stale)`.
The 24 h and 14 h limits (steps 4–5)
go by whole clock minutes (seconds dropped on both ends), the way the HH:MM
entry counts them, so a shift is never saved as `HH:MM–HH:MM` = 0 min.
Elapsed time (`elapsed_minutes`, "Xh YYm ago", `start_epoch_ms`) is real
time via the epoch, so the night the clocks go back counts the repeated hour.
The entry holds only HH:MM and its pay goes by the clock, so that shift is
saved an hour shorter than it took (in spring an hour longer). The saved
result then has `clock_change`, the whole minutes the clock time (before any
rounding) is longer (60) or shorter (-60) than the real one, and the toast
says why; it is left out on every other night.
A start in the repeated hour's second pass is kept in `session.json` with an
optional `"start_fold": 1` (older files without it load as before).

### 6.1a Pausing — `timer_pause()`, `timer_resume()`
A running shift can be paused any number of times. `session.json` holds the
pauses as `"pauses": [[start, end], …]` in epoch seconds, `end` null for the
one going on; the key is left out while there are none. Both calls write the
file first: a write failure → `error(save_failed)` and nothing has changed.
Pausing with the PC's clock a minute or more before the start →
`error(clock_behind)`, as STOP does (§6.1): the shift stays running.

**The end while paused** is when the pause began, not when STOP was pressed.
Every step of §6.1 (elapsed time, under a minute, 14 h, 24 h) goes by that end,
`stop_shift` reads "Stop the shift started at HH:MM and save it? It ends at
HH:MM, when it was paused.", and the saved result carries `ended_at_pause:
true` so the toast can say so. A pause that began after STOP was pressed
doesn't move the end. `ended_at_pause` isn't set when the end came from
elsewhere (the 8 h cap, `timer_stop_at`, recovery).

**The break.** The time paused between start and end, in whole minutes
(nearest), is the shift's `break_minutes`; elapsed times and the limits above
stay clock time, breaks included. With Automatic break on, the longer of the
two is saved, never the sum: `break_auto` is true when the automatic one is as
long or longer, false when the pauses are. A break is always shorter than the
shift. When the automatic one is saved, the paused time goes along as
`paused_minutes`: however the shift is edited later, its automatic break is
never shorter than that, also when the rule no longer gives it one. A break
the user chooses (`break_minutes` or `break_auto: true`, §6.5) drops it. The
same goes for `timer_stop_at` and `recovery_resolve('save')`.

**Rounding** (`Settings.rounding`): when the saved length is whole steps, the
paused minutes go to the nearest 15 (7 min → none, 8 → 15) before they are
compared with the automatic break, unless that would leave nothing of the
shift. `rounded.before` carries the exact times and the exact break, so Keep
exact brings both back.

**From the tray menu** Python runs the same calls itself (`timer_stop` with
source `tray`) and tells the page by events (§11): `timer:changed`, plus
`data:changed {reason:'timer'}` after a save. A stop that must ask opens the
window and emits `timer:stop-requested`; the page then runs its normal STOP.
`save_failed` and `recovery_pending` open the window too.

### 6.2 Timer start — `timer_start(mode, time, job_shift, confirm)`
- Running → `error(already_running)`; recovery pending → `error(recovery_pending)`.
- `job_shift` = given ‖ default job; blank → `"—"`.
- `mode:'now'` → start now → `ok{timer}`.
- `mode:'at'`: `time` parsed with `parse_time_input` (invalid → `invalid`).
  If `start_time_needs_confirm` is false → start at `resolve_start_time` → `ok`.
  Otherwise `needs_confirm(start_ahead)` ("It's HH:MM now, so the next T is
  still ahead. Start the shift now, or from T yesterday/today (Ddd DD Mon)?").
  `now` → start now; `earlier` → start at resolved time; `cancel` → `cancelled`.
  `now` is evaluated at re-call time.
  When no `start_ahead` was needed but the resolved start is ≥6 h behind now
  → `needs_confirm(start_backdate)` ("It's HH:MM now. Starting from T today
  puts Xh YYm on the timer straight away. …"), same answers. The start dial
  pre-answers both kinds with `earlier`: the user already picked the time.

The start buttons: "START NOW" (`now`), "⏰ {default_start_time}" (`at` default),
"▾" / right-click opens the time picker then `at` with the picked time.

### 6.3 Crash recovery
`bootstrap().data.recovery` is non-null when `session.json` holds a valid
session (an invalid one is cleared silently). It carries `start_iso`,
`job_shift`, `pauses` (as in `TimerState`), `elapsed_minutes`, `over_limit`
(≥8 h), `suggested_end` (start+8 h when over limit, else now). For a shift that
was paused, `suggested_end` is when the pause began and `elapsed_minutes`
counts up to it; `over_limit` is then only true from 24 h, where the start+8 h
suggestion is back. So `over_limit` always means "`suggested_end` is a guess".
The frontend shows `RecoverShiftModal`
**after** the changelog modal; START is blocked until resolved. `resume` keeps
the pauses (a paused shift comes back paused), `save` takes them as the break
(§6.1a).

- `resume` (also Esc / closing the modal) → timer runs from the saved start;
  `ok{timer, recovery:null}`; frontend jumps to the start's month. When
  `over_limit`, Esc only puts the modal aside (no call; the Timer view's
  "blocked" banner offers it again) and Save takes the first focus.
- `save` with `end` → invalid end → `invalid(field:'end')` ("End time must be a
  valid time (e.g. 17:00)."); end = start minute → `invalid(field:'end')`
  ("End time must be after the start (HH:MM)."); > 14 h →
  `needs_confirm(long_entry)` (token = `start_iso`, payload keeps `recovery`). OSError → `error(save_failed)` and
  `recovery` returned again with `suggested_end = end` (modal stays). OK →
  clear session → `saved{entry, recovery:null, overlap_warning?, rounded?,
  clock_change?}`;
  frontend shows the entry (and the warning, or the rounding with Keep exact,
  as a toast; §6.1).
- `discard` → `needs_confirm(discard_shift)` → `discarded{recovery:null}`.

### 6.3a Running shift — `timer_stop_at`, `timer_adjust`
Both → `error(not_running)` when idle.

`timer_stop_at(end)` saves the running shift as ending at `end`, the first
such HH:MM after the start (so a shift left running for days can still be
saved with its real end). Unparseable → `invalid(field:'end')`; end = start
minute → `invalid` ("End time must be after the start (HH:MM)."); an end
still ahead of now → `invalid` ("T hasn't come yet (it's HH:MM now)."); >14 h
→ `needs_confirm(long_entry)` (token = `start_iso`); then as `timer_stop`'s
save (§6.1 step 6, `save_failed` keeps it running). The end is taken as given,
also while paused; the pauses before it are the break. Right-click on STOP
(or Shift+F10 / the menu key) opens a menu: Stop now, Stop at an earlier
time… (a small HH:MM field for it, prefilled with now), Change the start
time… and Change the job… (`timer_adjust`).

`timer_adjust(start_iso, time?, job_shift?)` changes the running shift and
rewrites `session.json` (atomic; a write failure → `error(save_failed)`, old
values kept). `start_iso` other than the running one → `error(stale)`.
`time` resolves like `timer_start('at')` to the last HH:MM at or before now;
one 0–6 h ahead → `invalid(field:'time')`. Moving the start earlier to ≥6 h
behind now → `needs_confirm(start_backdate)` with `earlier` / `cancel`; its
text and `elapsed_minutes` leave pauses out, like the clock.
While paused, a start in or after the minute the pause began →
`invalid(field:'time')` ("The shift was paused at HH:MM, so it has to start
before that."). Finished pauses are kept as they are, and only the part inside
the shift counts in the end, so moving the start back again loses nothing.
`job_shift` blank → `"—"`; `null` keeps it. → `ok{timer}`. In TimerView the
running status line's start time and job are buttons opening the same field.
The ring's line under the clock reads "62% of 8h · done 16:30", then
"8h reached" / "0h 45m over 8h" (`targetText`).

### 6.4 Inline edit — `update_entry_field(id, field, value, confirm)`
JS owns the editor (Enter = strict, Tab/blur/click elsewhere/scroll = lenient,
Esc = revert, ` +1` suffix stripped, red state cleared once the text parses,
Alt+Tab keeps the editor open). Python:
- `value` parses to the stored value → `ok{unchanged:true}`.
- Unparseable → `invalid(field)`. JS: strict → keep open, red, select all;
  lenient → close, revert, status `"Invalid time, not saved"` (only if the
  text differs from the original).
- Entry gone → `error(not_found)` (JS just closes the editor).
- Both times set and > 14 h → `needs_confirm(long_entry)`
  ("09:00–23:30 is 14h 30m (ending the next day). Save it anyway?");
  `cancel` → `cancelled` and JS **reopens the editor with the typed text**.
- Then a new overlap → `needs_confirm(overlap)`; `cancel` behaves the same.
- OSError → `error(save_failed)`; JS shows the error and reopens the editor
  with the typed text (original kept for the unchanged check).
- OK → `saved{entry, token, before}`; JS refreshes the month, keeping
  selection/scroll, and shows "Changed the shift … ." with **Undo** (§6.6).

Leaving the month, opening Settings/Add/Edit/Delete/Export/month picker and
closing the app first commit an open edit; if that does not succeed the action
is abandoned (`editGuard.commitEdits()` → `false`).

### 6.5 Entry add/edit — `save_entry(draft, confirm)`
Draft fields are raw text. Validation order and messages as `EditEntryDialog._save`:
`invalid(date)` "Enter the date as YYYY-MM-DD or D.M.YYYY (e.g. 2026-09-23 or
23.9.2026).", `invalid(time_in)` "Time In must be a valid time (e.g. 09:30).",
`invalid(time_out)` "Time Out must be a valid time (e.g. 17:00)." (empty
time_out allowed), `invalid(note)` "Notes can be at most 200 characters." (the
note is trimmed and made one line; a draft without `note` keeps the stored
one, `""` clears it), `invalid(break_minutes)` "Break must be whole minutes
(e.g. 30)." / "Add an end time to save a break." / "The break must be shorter
than the shift.", `invalid(job_shift)` for a line break / control
character or a name over 100 characters — except when an edit sends back the
stored job unchanged (trimmed, or with its line breaks dropped by the one-line
input): an entry imported before those rules then keeps its job as stored.
>14 h → `needs_confirm(long_entry)`, then a new overlap →
`needs_confirm(overlap)` (an edit that keeps an overlap it already had isn't
asked again). The break: `break_minutes` in the draft is one the user typed;
`break_auto: true`, or a new entry without either, goes by Settings →
Automatic break; an edit without either keeps the stored one. When the times
change, an automatic break is worked out again (never shorter than the
entry's `paused_minutes`, §6.1a) and a typed one stays:
`invalid(break_minutes)` "The 45 min break doesn't fit in a 0h 30m shift.
Shorten the break first." (`update_entry_field` answers the same). OSError →
`error(save_failed)` — modal stays open with everything typed. OK →
`saved{entry}`; modal closes, view jumps to the entry's month and selects it.
New-entry defaults (date = today if viewing the current month, else the 1st of
the viewed month; job = default job; time in = default start; time out =
+8 h) and the live duration line ("Duration: 8h 00m (+1 day) — unusually
long", "No time out yet — the shift counts as 0h") are computed in JS
(`lib/time.ts`).

### 6.6 Delete + undo
`delete_entry(id)` → `needs_confirm(delete_entry)` ("Delete the shift on Tue 23
Sep, 09:00–17:00?") → `ok{deleted, description}` / `error(save_failed)` /
`error(not_found)`. JS refreshes and shows a toast `"Deleted the shift {description}."`
with **Undo** for 8 s; Ctrl+Z triggers it only while the toast is visible and
no modal is open. Undo → `restore_entry(deleted)` → `saved` (jump + select,
toast `"Restored the shift {description}."`) or `error(save_failed)` → toast
`"Could not restore the shift {description}."` with **Retry** (same entry kept).

Adds and edits (modal save or inline edit) can be undone the same way: their
`saved` result carries `token` (the saved entry's fingerprint) and `before`
(the entry as stored before, keys from a newer version included; `null` for
an add). The toast ("Added the shift …" / "Changed the shift …") offers
**Undo** for 8 s (Ctrl+Z too). Undo of an add →
`delete_entry(id, [{kind:'delete_entry', choice:'delete', token}])`; undo of
an edit → `revert_entry(before, token)`. Both only act while the entry still
matches `token`: otherwise `error(stale)` and JS says the shift was changed
since; a shift already gone → `error(not_found)`.

### 6.7 Changelog
`bootstrap().data.changelog` is the list of versions newer than
`last_seen_version` (null on first install or same version), newest first.
Shown once, before recovery.

### 6.8 Close
Native close → Python `closing` handler cancels it and emits
`close:requested` (when the close guard is on). JS calls `close_ack()` first,
always. If it never came, the page's script has failed: the next X or Quit, at
least 10 s after the first unanswered request, closes the window as if the page
hung (session kept for recovery). A request that was answered is never forced,
and nothing closes by a timer. Then:
1. If a modal is open: restore/focus the window and that modal; stop.
2. `editGuard.commitEdits()`; false → stop.
3. `editGuard.settleBeforeClose()`; false → stop. Settings registers a close
   guard: with unsaved changes it calls `open_window()` (Quit in the tray menu
   may find it hidden) and asks Save / Discard / Cancel. Cancel and a save that
   fails keep the app open. Navigation doesn't run close guards.
4. `runFlow(api.close_app)`:
   - Not running → placement saved, window destroyed. That includes a shift
     stopped from the tray menu while `close_running` was on screen: any answer
     but `cancel` then closes. The question is out of date by then, so the page
     listens for `timer:changed` with `running: false` while it is open.
   - Running → `needs_confirm(close_running)` ("A shift is running (started
     HH:MM, Xh YYm ago). …"; while paused "A shift is paused (started HH:MM,
     paused since HH:MM). …"). `cancel` → `cancelled`. `close` → quit (session
     kept for recovery). `stop_close` → runs §6.1 with source `close` (can
     chain `over_24h`/`discard_shift`); if that ends `saved`/`discarded` → quit;
     `cancelled`/`error` → stay open and return that result.
   - Every result that quits carries `quit: true`; Python saves the placement
     and destroys the window, so the promise may never resolve.

### 6.9 Settings save — `save_settings(draft)`
One locked transaction (single `_load_raw`/`_save_raw`).
`invalid(default_start_time)` "Default start time must be a valid time (e.g.
09:30)."; `invalid(pay_rate)` "Pay rate must be a positive number (e.g. 20 or
20,50)." (`parse_pay_rate`); `pay_rates`, the whole history as `[{from,
rate}]`, wins over `pay_rate`, which on its own is a new rate from today:
`invalid(pay_rates)` "Give each pay rate a date of its own and a positive
number (e.g. 20 or 20,50)."; `invalid(break_rule)` "The break must be 1 to 240
minutes and shorter than the shift it's for."; `invalid(target_hours)` (must be 1–24);
`invalid(rounding)` "Rounding must be up, down or to the nearest 15, 30 or 60
minutes." (exact keys `enabled` bool, `mode`, `step` int; nothing is written);
`invalid(reminders)` "The reminder time must be a time like 09:00." / "Choose
at least one day for the reminder." / "Remind after a whole number of hours, 1
to 23." (exact keys, see §8); `invalid(balance)` "The balance needs a date to
count from (e.g. 1.1.2027)." / "The balance can count from 1.1.2000 at the
earliest." / "Hours per day must be more than 0 and at most
24." / "Choose at least one workday." / "The starting balance can be at most
1000 hours either way." (exact keys, see §8); `invalid(supplements)`, the
whole list, nothing written: "There can be at most 20 supplements." / "Give each
supplement a name of at most 40 characters, with no control characters." / and,
after the supplement's name and ": ", "Choose at least one day." / "The start
must be a time like 18:00." / "The end must be a time like 22:00." / "The amount
must be more than 0, and at most 1000 € an hour or 500 %." / "Give the first day
it applies (e.g. 1.1.2027)." / "The last day must be a date, and not before the
first." (exact keys, see §8);
OSError → `error(save_failed)` "Settings could not be written: …". OK →
`saved{settings, shifts}`. Back/Esc with unsaved changes asks "Save changes?"
(frontend, yes/no/cancel); leaving without saving reverts the appearance
preview via `set_theme`. Pay rate is shown with `repr`-style shortest text
(`20.125` stays `20.125`) — `Settings.pay_rate_text`.

### 6.9a Job shifts
`shifts.txt` is the list: the visible names in display order, and still fine
to edit in Notepad. `data.json` only adds `hidden_shifts: string[]`. Visible =
the file's names, then names saved entries have that are neither in the file
nor hidden; a name in the file is visible even when it is also in
`hidden_shifts`. Names are the same when only case or outer spaces differ.
Every change is written at once. A rename or a hide writes `data.json` first,
adding or showing a name `shifts.txt` first, so a failure in between leaves a
name visible, never lost.

- **Rename.** `everywhere` changes every entry in one save. `list` leaves the
  entries and hides the old name, or it would come back through them. A
  `new_name` that is another shift already makes the two one, under that
  shift's own spelling, and the question says so (without entries on the old
  name nothing is asked). A hidden shift stays hidden, unless merged into a
  visible one. The stored default, the running shift and an unfinished shift
  waiting for recovery follow, whichever answer.
- **Hide.** Entries keep the name. One that neither an entry nor the open
  shift has is simply removed. Hiding the stored default clears it; Undo puts
  the name back, then the default (`set_default_job_shift`) unless another was
  chosen meanwhile, then the order, and reads the settings again.
- `Settings.default_job_shift` is the stored one (`''` = none, on purpose);
  never set, or hidden: the first visible shift.

`saved` (and `error(save_failed)`, as `data.json` may have been written by
then) emits `data:changed {reason:'shifts'}` + `timer:changed`. A Settings
form that is open holds its own `default_job_shift`: take the new one, or
Save writes the old name back.

### 6.9b Time off
`absences` in data.json: date ranges with both ends included, sorted by `from`.
Rows this version can't read are skipped and stay in the file; keys it doesn't
know survive an edit, a delete and its Undo. Time off never adds hours, shifts
or money, and isn't on exported sheets.

`save_absence` takes dates as typed (`parse_date_input`: `5.7.2027`, `5.7.`,
ISO). An empty `to` is one day; a `to` without a year is in the year of `from`.
- `invalid(from)`: "Enter the first day (e.g. 5.7.2027)."; more than 10 years
  back or 3 years ahead; or a day is taken: "Holiday 5.–16.7.2027 is already on
  those days." (an edited row's own days are free).
- `invalid(to)`: "Enter a last day on or after the first (e.g. 16.7.2027).";
  over 3 years ahead; or over 366 days at a time.
- `invalid(kind)`, and `invalid(note)` as for an entry's note.

A change emits `data:changed {reason:'absence'}` + `timer:changed` (for
`day_off`). Where it counts: no start reminder (§8 `reminders`), streaks (§9),
the pet (§10.2), the balance (§10.4).

### 6.10 Updates / DLC
Startup: Python checks in the background and emits `update:available`
(app) and `dlc:update` (DLC). While the app stays open Python re-checks the
app release once every 24 h (a manual check resets the clock; never while
`install_update()` is downloading/installing) and emits `update:available`
again only for a version it hasn't announced yet. One update prompt at a time
(frontend guard).
"Version X is available (you have Y). Download and install now? (The app will
close and relaunch automatically.)" → the page settles what is unsaved as when
closing (§6.8; Cancel installs nothing) → `install_update()`. A non-frozen run
returns `error(not_frozen)` → "Updates can only be installed from the
installed app, not when running from source."
Manual "Check for updates": `check_updates()`; up to date → "You're up to
date (vX)." plus the DLC note when a newer DLC exists.
Update/DLC HTTPS (`services/net.py`) trusts the Windows certificate store plus
certifi's Mozilla roots. A certificate failure comes back as a plain
explanation instead of `CERTIFICATE_VERIFY_FAILED`. `check_updates()`'s
`error(network)` message names the cause in plain words — no connection/DNS,
timeout, GitHub rate limit (403/429) or other HTTP error — never the raw
exception text (that goes to the error log). A failed check shows an
"Open download page" link and a failed update offers the same
(`open_download_page()`).
DLC section states come from `DlcStatus` (§8).

## 7. Bootstrap payload

```ts
Bootstrap = {
  version, frozen, dev, today, now_epoch_ms,
  settings: Settings, shifts: string[], timer: TimerState,
  dlc: DlcStatus, changelog: ChangelogBlock[] | null, recovery: Recovery | null,
  data_recovery: {source, damaged_copy, reason: 'damaged'|'missing'} | null,  // once, after a backup replaced data.json
  month: {year, month},          // initial view (today)
  error_log, data_dir, shifts_file
}
```

## 8. Shared shapes

- `WorkEntry {id, date, job_shift, time_in, time_out, note?, break_minutes?,
  break_auto?, paused_minutes?}` (time_out `""` = open; `note` ≤ 200 chars,
  one line, stored in
  data.json only when not blank; `break_minutes` is the unpaid break, shorter
  than the shift, `break_auto` says it came from the rule and `paused_minutes`
  how long the timer was paused under a longer automatic break, §6.1a; all
  three stored, and `paused_minutes` sent, only when set).
- `EntryRow = WorkEntry + {minutes: number|null, gross_minutes: number|null,
  rate: number|null, supplement, overnight, display_date ("Tue 23 Sep 2026"),
  time_out_display ("06:00 +1"), week_key ("2026-W39"), note ("" when none),
  break_minutes (0 when none), break_auto}`. `minutes` is **paid** time, the
  clock time `gross_minutes` without the break; `rate` is the one on the
  entry's date (null while the settings can't be read), and `supplement` the
  euros the supplements (`Settings.supplements`) add to `minutes / 60 * rate`,
  to the cent, 0 without any. Euros round a half cent up everywhere, as Excel
  does (`utils.round_money`, `money` in `lib/pay.ts`).
  Every total of minutes in this document is paid
  time, and earnings are summed entry by entry, supplements included (added up
  unrounded, so a total can differ by a cent from the rows' `supplement`s).
  `list_month` rows also carry `overlap: boolean` (overlaps another saved
  entry, including one from the day before) — the list shows a ⚠ by the date —
  and `overlap_with: WorkEntry[]`, the entries it overlaps (empty when none);
  the ⚠ names them and jumps to the first. `supplement_exact` there is
  `supplement` before rounding: a filtered month adds these up, so it comes to
  the same cent as `list_month`'s own totals.
- `JobShift {name, hidden, uses}`: a row of Settings → Job shifts, `uses` = how
  many entries have it. `all` lists the visible ones in display order, then the
  hidden; `shifts` the visible names.
- `Absence {id, from, to, kind, note}`: time off (§6.9b), `kind`
  `'holiday'|'sick'|'flex'|'other'` ("Holiday", "Sick leave", "Flex day",
  "Other day off"), `note` `""` when none. `AbsenceRow = Absence + {workdays}`:
  its days on the work week (`balance.days`) that aren't public holidays.
- `TimerState {running, start_iso, start_epoch_ms, job_shift, default_job_shift,
  default_start_time, pay_rate, recovery_pending, pauses, day_off}` — idle: start fields
  null, `pauses` empty. `day_off: AbsenceKind|null` is today's time off, for the
  idle line.
  The JS clock ticks from `start_epoch_ms`; Python is authoritative on stop.
  `pauses: [startMs, endMs|null][]` in time order, epoch ms like
  `start_epoch_ms`; the shift is paused when the last one's end is null.
- `Recovery {start_iso, start_epoch_ms, job_shift, pauses, elapsed_minutes,
  over_limit, suggested_end}` (§6.3).
- `Settings {appearance, default_start_time, pay_rate, pay_rate_text,
  pay_rates: [{from: IsoDate, rate}], break_rule:{enabled:false,
  min_shift_minutes:360, deduct_minutes:30},
  default_job_shift, export_format:'Simple'|'Full', export_include_pay,
  export_include_names:false, employee_name:'', manager_name:'',
  rounding:{enabled:false, mode:'nearest', step:30},
  reminders:{long:true, long_hours:10, start:false, start_time:'09:00',
  start_days:[0,1,2,3,4]}, balance:{enabled:false, from: IsoDate,
  day_minutes:450, days:[0,1,2,3,4], opening_minutes:0},
  supplements: Supplement[], autostart:{available, on},
  ui_prefs: {lulz:false, reduce_effects:false, lulz_sound:false,
  liquid_glass:false, target_hours:8, pet:'off', pet_name:'', pet_hint_seen:false,
  pet_skin:'classic', zoom:100, tray_icon:true, close_to_tray:false,
  tray_told:false, language:'en'}}`. `pet_skin` is `'classic'|'cosmic'|'neon'|'gilded'|'legend'`
  (a look not yet unlocked by the pet's level is drawn as classic).
  `employee_name` / `manager_name` are printed after EMPLOYEE: / MANAGER: (B3 /
  B5) on the Full sheet only while `export_include_names` is on (default off;
  a draft that leaves it out keeps it; turning it off keeps the names saved);
  `''` leaves the line blank, as before. They are saved
  through `save_settings`, trimmed with inner whitespace collapsed, at most 60
  characters with no control characters (`invalid(field:'employee_name'|
  'manager_name')`); a draft that leaves a name out keeps the stored one.
  `rounding` is Settings → Round shift times (§6.1): `mode`
  `'nearest'|'up'|'down'`, `step` `15|30|60`. It is a top-level key in
  data.json; a hand-edited bad value reads leniently (unknown parts fall back
  to the default, a non-bool `enabled` reads as off) but `save_settings` is
  strict. The Settings form always sends it whole; a draft that leaves it out
  keeps the stored one.
  `pay_rates` is the rate history in date order, one row or more; `pay_rate`
  is today's rate. `break_rule` is Settings → Automatic break: shifts of
  `min_shift_minutes` or more are saved with an unpaid break of
  `deduct_minutes` (1–240, shorter than the shift). It is read and saved like
  `rounding`, and shifts already saved don't change with it.
  `reminders` is Settings → Reminders, shown by Python as tray notifications
  (`webapp/reminders.py`). `long`: once per shift, when the timer has run for
  `long_hours` (1–23) since the start, breaks included, and once per pause
  after an hour paused. `start`: on `start_days` (0 = Monday, sorted, at least
  one while `start` is on), between 15 minutes and 4 hours after `start_time`
  (`HH:MM`), when no timer runs and no shift is saved for the day. Never on a
  day off or a public holiday. Read and saved like `rounding`.
  `balance` is Settings → Time balance (§10.4), counted from `from` (default the
  1st of this month): `day_minutes` (1–1440) are expected on each of `days`
  (0 = Monday, sorted, at least one), `opening_minutes` (signed, within ±60 000)
  is carried over. `days` is the work week for time off (`workdays`) even while
  the balance is off. A bad stored value reads as the default, whole.
  `supplements` is Settings → Supplements, `[]` until the user adds one:
  `Supplement {name, days, from, to, unit:'eur'|'percent', amount, since,
  until: IsoDate|null}`, at most 20, in the user's order. `name` is 1–40
  characters, trimmed with inner whitespace collapsed; `days` 0 = Monday to
  6 = Sunday and 7 = public holidays (sorted, at least one). `from`/`to` are
  `HH:MM`; a `to` that isn't after `from` is on the next day, so `00:00` to
  `00:00` is the whole day. `amount` is euros an hour, or percent of the
  hourly rate on the shift's date (above 0, at most 1000 or 500). The date the
  window starts on decides: its weekday, whether it is a public holiday, and
  `since` ≤ it ≤ `until`. Rules that overlap add up, and an unpaid break is
  shared out evenly over the shift (`PayRates.extra` in utils.py and
  `lib/supplements.ts`, both checked against
  `tests/fixtures/supplements.json`). A draft sends the whole list, or leaves
  it out to keep it. A bad rule in data.json is left out here but stays in the
  file.
  `autostart` is Start with Windows as Windows has it: `available` is false
  when the app isn't installed (or it can't be read). Changed by
  `set_autostart`, never by `save_settings`.
  `tray_icon` (default on) shows the icon by the clock; `close_to_tray`
  (default off) makes the window's close button hide the app there, and only
  counts while the icon is on.
  `pet` is `'off'|'familiar'|'wizard'`; `pet_name` is stored trimmed with inner
  whitespace collapsed, at most 24 printable characters (`''` = the default name
  "Tähti" / "Weleho"); a bad name is `invalid(field:'pet_name')`.
  `pet_hint_seen` (default off) is set once the Timer card's one-time pet offer
  is answered, or the pet is changed in Settings; the offer shows only while
  `pet` is `'off'` and this is false.
  `lulz_sound` (default off) enables the synthesized fire sound; it only plays
  while Lulz is effective. `liquid_glass` (default off) turns on the iOS-style
  Liquid glass appearance (see `stores/glass.ts`). `zoom` (default 100) is the
  in-app UI zoom in percent, 80 to 150 in steps of 10 (Ctrl+= / Ctrl+- / Ctrl+0,
  `lib/zoom.ts`); anything else is `invalid(field:'ui_prefs')`, and a bad stored
  value reads as 100. `tray_told` is true once the "Still open in the tray" note
  has come: the app sets it, and it can't be set back to false. `language` (`'en'`, default, or `'fi'`) is the app's
  language: `webapp/app.py` opens the page with `?lang=fi`, and the page reads
  it once, at load, so after saving another one it opens itself again
  (`lib/i18n/switchLanguage.ts`). Python's messages follow the saved one from
  the next call. Anything else is `invalid(field:'ui_prefs')`, and a bad stored
  value reads as `'en'`. Frontend and backend ship
  together: `merge_ui_prefs` rejects unknown keys. Bool prefs are read leniently (a non-bool stored
  value falls back to the default) but saved strictly (non-bool → `invalid`).
- `DlcStatus {state:'missing'|'ok'|'incompatible', version, update_version,
  message, ocr_available, built_in}` (`ocr_available` = Import ▸ From image
  enabled; `built_in` = run from source, where image_ocr.py is the checkout's own
  file: `update_version` is null and the page offers no install or remove).
- `OcrCandidate {date, job_shift, time_in, time_out, raw_line, confidence:
  'ok'|'uncertain'}` — the API renames the DLC's `_raw_line`/`_confidence`.
  Uncertain rows are highlighted; all rows start checked.
- `ChangelogBlock {version, items}`.

## 9. `list_month` payload

```ts
MonthData = { year, month, label: "October 2026", pay_rate,
  entries: EntryRow[],          // sorted by date, time_in
  weeks: WeekGroup[],           // ISO-week groups, sorted by (iso_year, week)
  total_minutes, earnings,
  holidays?: Record<IsoDate, string>,  // Finnish public holidays this month
  absences?: AbsenceRow[],             // time off touching this month, by date
  missing_days?: IsoDate[] }           // past workdays with no shift
WeekGroup = { key:"2026-W39", iso_year, week, entry_ids: string[],
  minutes, earnings }
```
Entries without a time_out count 0 minutes. `holidays` comes from
`holidays.py` (computed locally, never stored): Uudenvuodenpäivä, Loppiainen,
Easter (Pitkäperjantai to 2. pääsiäispäivä), Vappu, Helatorstai, Juhannusaatto
and -päivä, Pyhäinpäivä, Itsenäisyyspäivä and Jouluaatto to Tapaninpäivä; two
on one date are joined with " / ". The table marks rows on a holiday, with the
name as a tooltip. Holidays on a weekday neither count toward nor break the
workday streak (`streak_5`, `streak_10`, Hall of fame), like weekends. Time off
with no hours is the same; a day off that was worked counts like any other day.
A week in which every workday was free doesn't break `weeks_4` / `weeks_12`.
An `AbsenceRow` here is whole, also when it goes on past the month.
`missing_days` (`missing.py`) are days before today on a workday of the balance
rule (also while the balance is off) with no entry, open or closed, no running
shift or one waiting to be recovered, no public holiday and no time off, and only on a weekday worked at least
twice in the 8 weeks before. The page lists them above the table; "Hide for this
month" is remembered in localStorage (`weleho.missingHidden`). Export to Excel
asks about them once, a CSV or a range doesn't. Export: on the 1st–5th, viewing
the current month, Export first asks "Export which month?" with last month as
the default when last month has shifts; exporting a month with no shifts asks
first. After a save the toast offers **Show in folder** (`reveal_export`).
Empty month → JS shows
"No shifts in {label}. Press START or + Add entry." Totals line:
"Total: H:MM (€x.xx)"; week row "Week N total H:MM (€x.xx)".

## 10. `get_stats` payload

```ts
StatsData = { start, end, granularity, pay_rate,              // today's rate
  mixed_rates: boolean,                                       // the shifts counted weren't all at one rate
  buckets: [{key, label, start, minutes, earnings, shifts}],  // every bucket in range, zero-filled
  totals: {minutes, earnings, shifts, worked_days},
  by_shift: [{job_shift, minutes, earnings, shifts}],          // minutes desc
  avg_per_worked_day: {minutes, earnings},
  longest: {entry: EntryRow, minutes} | null,
  open_entries }                                              // entries with no time_out (excluded)
```
Bucket keys: day `2026-10-29` (label "Thu 29"), week `2026-W44` (label "W44",
start = Monday), month `2026-10` (label "Oct 2026"). An entry belongs to its
start date's bucket. `worked_days` = distinct dates with minutes > 0.
Zero-length entries (`time_in == time_out`, or unreadable times) are skipped:
they are neither shifts nor `longest`, as for achievements.

### 10.1 `get_achievements` payload

```ts
Achievement = { id, title, desc, icon,          // medal file in assets/medals (the id, or an earlier medal reused)
  tier: 'bronze'|'silver'|'gold'|'legendary',
  hidden,                                       // show "???" + hidden_<tier> medal until met
  progress: {cur, goal, unit},                  // unit: shifts|h|days|weeks|€; cur ≤ goal
  met_on: IsoDate | null }
```
Derived from the stored entries every call (`achievements.py`); only the
acknowledged set is stored (`data.json` `achievements_seen: {id: date}`), and an
acknowledged achievement stays unlocked even if its entries are later deleted.
`newly` = met and not yet acknowledged. `first_run` = nothing was ever
acknowledged: show one summary toast ("You've already earned N achievements")
and ack all of `newly`, instead of one celebration each. Otherwise celebrate each
of `newly`, then ack them. The frontend asks after bootstrap, whenever a
shift ends (saved, discarded, recovered or stopped elsewhere), after entry
saves/deletes and on `data:changed`. While a shift is running (or
`recovery_pending`) it celebrates and acks nothing, not even a first-run
backfill, so the shift's unlocks stay in `newly` (and `first_run` stays true)
and pop up after the shift ends.

### 10.2 `get_pet_stats` payload

`lifetime_minutes` sums every closed shift up to today; `days` has the minutes per
start date for the last 56 days (today included, empty days left out). Open and
future entries don't count, as for achievements. `off` has the days of time off in
the same 56 days, in order, worked or not: one with no minutes in `days` should ask
nothing of the pet, like a public holiday. `first_shift` is the date of the earliest
closed shift up to today, null before one; on its anniversary the pet has a line for
the first pat of the day. The frontend derives the pet
from it (`views/pet/petLogic.ts`): energy = hours in the last 7 days ÷ (target ×
usual workdays in those 7 days), usual workdays being the weekdays worked on at
least twice in the 8 weeks; level n needs 10·(n−1)^1.5 lifetime hours (level 1 at 0 h); the running
timer adds its elapsed time live, on the day the shift started. It refreshes on the same triggers as achievements.

### 10.3 `get_records` payload

```ts
RecordsData = { total_shifts, first_shift_date: IsoDate|null, days_since_first: number|null,
  longest_shift: {entry: EntryRow, minutes} | null,
  best_day: {date: IsoDate, minutes} | null,
  best_week: {key: '2026-W44', start: IsoDate /* Monday */, minutes} | null,
  most_shifts_week: {key, start, shifts} | null,
  best_month: {key: '2026-10', minutes} | null,
  earliest_start: {entry: EntryRow, time: 'HH:MM'} | null,
  latest_finish: {entry: EntryRow, time: 'HH:MM', next_day: boolean} | null,
  streak: {current, best} }                     // workdays at target in a row
```
Derived from the stored entries every call (`records.py`), nothing stored. The
shifts counted are the ones achievements count: closed, readable, not
zero-length, not dated after today, each on its start date (so an overnight
shift's 02:40 finish is `next_day` and beats a 23:00 one). Ties go to the
earliest. Weeks are ISO weeks, so one can span two months or two years.
`streak` follows `streak_5`'s rules with the `target_hours` UI pref: Mon–Fri
only, weekends, public holidays and time off with no hours neither count nor
break it, a weekday below target breaks it,
and today doesn't break `current` before it is done. Every record is `null`
(streaks 0) until something counts. The Achievements sheet shows it as the
Hall of fame and asks on the same triggers as achievements.

### 10.4 `get_balance` payload

```ts
BalanceData = { enabled, from: IsoDate,
  as_of: IsoDate,                               // the last day counted
  opening_minutes, balance_minutes,             // signed
  week: {worked, target}, month: {worked, target},  // the current ones, minutes
  months: [{key: '2026-12', label: 'December 2026', worked, target, balance}] }
```
`balance.py`, worked out on every call. Balance = opening + worked − target over
`from` … yesterday, plus today once today's hours reach today's target (so on a
day with no target, today always counts). Worked = paid minutes of closed
shifts on their start date; the running shift counts once it's saved. The target
of a day is `day_minutes` on `days`, and 0 on other days, on public holidays and
on `holiday`, `sick` and `other` time off; a `flex` day keeps it, which is what
uses up the balance. `week`, `month` and `months` cover the same days, so none
before `from`. `months` are the last 12 counted, oldest first, ending with this
month; `balance` is the running balance when the month ended, or as of now. With
`from` still ahead it is empty and the balance is the opening one.

## 11. Events (Python → JS)

Single channel: `window.dispatchEvent(new CustomEvent('weleho', {detail:{name,
payload}}))`, emitted only by the `EventBus` pump thread. Subscribe with
`onEvent(name, handler)` from `lib/api`.

| name | payload |
|---|---|
| `close:requested` | `{}` |
| `app:activate` | `{}` — second instance launched; window restored/focused |
| `window:visibility` | `{visible, focused, maximized}` — pause mesh/fire when hidden |
| `update:available` | `{version, current}` |
| `update:installing` | `{version}` |
| `update:failed` | `{message}` |
| `dlc:update` | `{version}` |
| `dlc:status` | `DlcStatus` |
| `timer:changed` | `TimerState` — any timer change not initiated by the awaiting call (e.g. stop during close, or the tray menu) |
| `timer:stop-requested` | `{}` — Stop in the tray menu needs an answer: the window is open, run the page's normal STOP |
| `data:changed` | `{reason: 'absence'\|'import'\|'ocr'\|'recovery'\|'restore'\|'restore_backup'\|'shifts'\|'timer'}` — refetch month/stats (`timer`: a shift saved from the tray menu; `shifts`: the job shift list, and maybe names in entries: refetch `get_job_shifts` too; `absence`: time off, refetch `list_absences` and `get_balance` too) |

## 12. Frontend file ownership

Parallel agents edit **only** their paths. Cross-cutting needs go through the
foundation-owned stores/registries below; ask the foundation owner for changes.

| owner | paths |
|---|---|
| **foundation** | `frontend/` scaffold (package.json, vite/svelte/ts configs, index.html, tests setup), `src/main.ts`, `src/App.svelte`, `src/lib/**` (api: `types.ts`, `index.ts`, `mock.ts`, `flow.ts`; stores; ui primitives incl. `ChoiceModal`, `ConfirmHost`, `Toasts`, `Modal`, `Button`, `TimePicker`, `Calendar`, `Combobox`; theme/tokens; `platform/harden.ts`; `time.ts`; `shortcuts.ts`), `src/fx/MeshBackground.svelte`, `src/fx/Intro.svelte` |
| **timer-agent** | `src/views/timer/**`, `src/fx/fire/**`, `src/views/modals/RecoverShiftModal.svelte`, `src/views/modals/CloseModal.svelte`, `src/views/modals/closeFlow.ts`, `src/views/modals/StopConfirm*.svelte` |
| **entries-agent** | `src/views/entries/**` (table, inline editor, `EntryModal`, `MonthPicker`, import/export actions) |
| **stats-agent** | `src/views/stats/**`, `src/charts/**` |
| **settings-agent** | `src/views/settings/**` (incl. update + DLC flows), `src/views/modals/ChangelogModal.svelte`, `src/views/ocr/**` |

### Foundation-provided seams (in `src/lib/`)
- `api/index.ts`: `api: Api`, `onEvent(name, fn) → unsubscribe`, `ready: Promise<void>`.
- `api/flow.ts`: `runFlow(call: (confirm) => Promise<Result>) → Promise<Result>`.
- `stores/confirm.ts`: `confirm(req) → Promise<choiceId>`,
  `registerConfirmRenderer(kind, Component)` (timer-agent registers
  `StopConfirm*` for `over_24h`/`long_shift`/`stop_shift`; `CloseModal` for
  `close_running`).
- `stores/app.ts`: `bootstrap`, `route` (`'main'|'stats'|'settings'`),
  `navigate(to) → Promise<boolean>` (commits inline edits when leaving main),
  `section` (`'timer'|'shifts'|'stats'`, top-bar segment; below 1080px only the
  active main section shows), `viewMonth {year,month}`, `pageVisible`.
- `stores/settings.ts`: `settings`, `applySettings(s, shifts?)`,
  `saveUiPrefs(partial) → Promise<boolean>`, `dlc`, `shifts`.
- `stores/motion.ts`: `motion: MotionLevel` (`'full'|'reduced'`, from
  reduce_effects + prefers-reduced-motion), `lulz` (forced off under reduced
  motion), `lulzSound` (`lulz && ui_prefs.lulz_sound`), `prefersReducedMotion`.
  `<html>` carries `data-motion` and `data-paused` (page hidden/minimised) for CSS.
- `stores/glass.ts` (re-exported from `stores/app.ts`): Liquid glass state.
  `glassMode: 'off'|'css'|'refract'` is `off` while `ui_prefs.liquid_glass` is
  off or `glassBlock` is set; `css` (tint, sheen and rim, no SVG refraction)
  under `reduce_effects`, after `refractBroken`, or when
  `CSS.supports('backdrop-filter', 'url(#a)')` fails (or the
  `glass/surfaces.ts` `REFRACT_ENABLED` kill-switch is false); else `refract`.
  `glassLive` (`glassMode !== 'off' && motion === 'full'`) gates the pointer
  light, gel press, thumb lens and materialize. `glassBlock:
  'transparency'|'contrast'|null` comes from `prefersReducedTransparency`
  (`prefers-reduced-transparency: reduce`) and `prefersHighContrast`
  (`prefers-contrast: more` or `forced-colors: active`); while set, the
  Settings switch is disabled and the app looks like the option is off.
  `refractBroken` (writable, session-only) is set on lens-map failure or by
  the frame guard. `startGlass()` (started next to `startTheme` in App) puts
  `data-glass="liquid"` on `<html>` in the css and refract modes and
  `data-refract="on"` in refract only; both attributes are deleted (never set
  to `off`) while the mode is `off`.
- Mock flags: `&glass` seeds `liquid_glass: true`; `&glassdebug` (DEV only)
  replaces every lens map with a hard left/right split for alignment checks.
- Liquid glass material (`lib/glass/`, `lib/theme/liquid.css`):
  - `liquid.css` holds the liquid tokens (dark and light, same keys) and the
    shared `.glass` treatment (tint + top sheen, specular conic rim at
    `--lg-light`, inner glow, `--lg-shadow-sit|float|overlay` via the
    `lg-float` / `lg-overlay` classes). Every selector is scoped under
    `[data-glass='liquid']` or `[data-refract='on']` (enforced by
    `tests/liquid.test.ts`), so nothing matches while the option is off.
    Components add their own scoped rules as
    `:global(:root[data-glass='liquid']) .x`; `lg-gel` marks chips that get
    the gel press (`scale` on `--lg-spring`).
  - `use:liquidGlass={'topbar'}` (or `{ key: 'pill', active }`) gives an
    element its own SVG refraction lens in the refract tier: it measures the
    border box, asks `glassRegistry` (`registry.svelte.ts`) for a
    displacement map (`lensMap.ts` pure field, `lensImage.ts` PNG encode,
    shared by key, LRU of 16 idle maps, at most `MAX_LENSES` = 6 lenses) and
    sets `--lg-filter: url(#id)` only once `<LiquidFilters />` has rendered
    that filter. Surfaces are tuned in `surfaces.ts`. `pulseLens(node)`
    briefly over-bends a lens (Segmented thumb press).
  - `<LiquidFilters />` (mounted by App only in refract) renders the filters,
    runs the frame guard (`frameGuard.ts`: median frame > 24ms sets
    `refractBroken`, dropping to the css tier) and drives the pointer light
    (`light.ts`, writes `--lg-light` on registered lens nodes only, while
    `glassLive` and the window is active).
- `stores/modals.ts`: `pushModal(focus) → {id, release}`, `modalOpen` (count),
  `topModal`, `focusTopModal()`. App marks the shell `inert` while
  `modalOpen > 0`.
- `stores/recovery.ts` (§4): `pendingRecovery: Recovery|null`,
  `offerRecovery(rec?)` (no arg → re-reads `get_recovery()`),
  `applyRecoveryResult(r)` (sets timer; clears the pending recovery only when
  the result's `recovery` is null / ok; on error reports and keeps it pending,
  so the modal is re-offered). App shows `RecoverShiftModal` after the intro
  and changelog, keyed on the recovery.
- `stores/confirm.ts` extras: `ConfirmRendererProps<K> {request, onchoose}`,
  `openSheet(Component, props) → Promise<T>` (component gets
  `SheetProps<P,T>` = props + `onclose(result)`), `choose`, `alert`,
  `askYesNo`, `askYesNoCancel`, `reportError(result, title?)`.
- `stores/timer.ts`: `timer: TimerState` + `elapsedSeconds` (1 Hz while
  running, paused when hidden), `setTimer(t)`.
- `stores/entries.ts`: `month: MonthData`, `refreshMonth()`,
  `showEntry(entry)` (jump to its month + select), `selectedId`,
  `setViewMonth(y, m)`, `shiftMonth(delta)`, `goToCurrentMonth()` (all commit
  edits first; resolve false if blocked).
- `stores/toasts.ts`: `toast(msg, {action?, label?, ms=8000}) → id`, `dismiss(id)`,
  `undoAvailable`, `runUndo()` (runs the newest toast action). At most 4
  show; trimming drops the oldest timed toast first, so sticky (`ms: 0`)
  ones stay. A repeat of a showing plain toast (same text and tone, no
  action) bumps its `count` (×N) and restarts its time. Countdowns pause
  while the stack is hovered or focused and while the window is hidden or
  in the background (at least 3 s left on resume).
- `stores/editGuard.ts`: `registerEditGuard(fn: () => Promise<boolean>)`,
  `commitEdits()`.
- `shortcuts.ts`: `registerCommand(name, fn)`; foundation binds keys. Names:
  `timer.toggle` (F5), `timer.pause` (F6), `entry.add` (Ctrl+N), `entry.edit` (Enter/F2),
  `absence.add` (command palette only),
  `entry.delete` (Delete), `undo` (Ctrl+Z), `export` (Ctrl+E), `import.menu`
  (Ctrl+I), `settings.open` (Ctrl+,), `month.prev` (Ctrl+←/PgUp),
  `month.next` (Ctrl+→/PgDn), `month.current` (Ctrl+Home), `settings.save`
  (Ctrl+S), `settings.back` (Esc). Shell shortcuts: `view.timer` /
  `view.shifts` / `view.stats` (Ctrl+1/2/3, main and stats), `stats.back`
  (Esc on Stats), `help.shortcuts` (? or F1 on every route; ? not while
  typing) opens the cheat sheet, and `wizard.secret` runs on the Konami code
  (↑↑↓↓←→←→BA, not while typing; a toast and some fx, nothing saved).
  `zoom.in` / `zoom.out` / `zoom.reset` (Ctrl+= or Ctrl++, Ctrl+-, Ctrl+0;
  every route, while typing and also inside a modal) step `ui_prefs.zoom`
  through `lib/zoom.ts` (CSS `zoom` on `<html>`; Popover and tooltips place
  themselves in layout px via `layoutRect`/`uiScale`); `harden.ts` leaves
  those keys to shortcuts.ts, which always stops the browser zoom.
  `palette.open` (Ctrl+K, every route, not over a modal) opens the command
  palette (`views/modals/CommandPalette.svelte`, items and fuzzy filter in
  `lib/commandPalette.ts`): it lists only items whose route matches and
  that have a registered handler (`hasCommand`), Undo only while a toast
  can undo; ↑/↓ choose, Enter runs, Esc closes. The
  key list lives once in `lib/shortcutList.ts` (`SHORTCUT_GROUPS`, with
  `SHORTCUT_LABELS` derived for tooltips); Settings and the cheat sheet both
  render it. Gating as v1.3: nothing while a modal is
  open; month keys not while typing; F5/timer keys not while Settings shows.
  The last registered handler wins (stack); unregister restores the previous.
  App registers fallbacks for `settings.open`, `undo` (`runUndo`),
  `month.prev`/`month.next`/`month.current` before views mount, so views
  override them.
- `ui/index.ts` barrel: `Button`, `Icon`, `Spinner`, `Progress`, `Kbd`,
  `GlassCard`, `Modal`, `ChoiceModal`, `TextInput`, `Field` (+ module export
  `describedBy(id) → '${id}-note'`), `Popover`, `Menu`, `TimePicker`,
  `TimeInput`, `Combobox`, `Calendar`, `CalendarPopover`, `MonthGrid`,
  `Segmented`, `Switch`, `ConfirmHost`, `Toasts`; actions `portal`,
  `clickOutside`, `tooltip`, `focusables`.
- `platform/harden.ts`: `harden() → undo` (blocks browser context menu, zoom, reload/devtools
  keys, file drops and middle-click navigation).

### View components App.svelte mounts

| path | props | exports / notes |
|---|---|---|
| `src/views/timer/TimerView.svelte` | — | Hero ring + start/stop/pause; registers `timer.toggle` and `timer.pause`. Hidden on `settings` route. |
| `src/views/entries/EntriesView.svelte` | — | Header (month nav, Add, Import ▾, status), table, bottom bar (Edit/Delete/Total/Export). Registers `entry.*`, `export`, `import.menu`, `month.*`; registers edit guard. |
| `src/views/entries/EntryModal.svelte` | `{entry: EntryRow\|null, defaultDate: string, template?: EntryDraft\|null, onclose: (saved: SavedEntry\|null) => void}` (`SavedEntry = {entry: EntryRow, undo: SaveUndo\|null}`, the toast's Undo) | mounted by EntriesView |
| `src/views/entries/MonthPicker.svelte` | `{year, month, onpick: (y,m)=>void, oncancel}` | mounted by EntriesView |
| `src/views/stats/StatsView.svelte` | — | lazy-loaded on `stats` route |
| `src/views/settings/SettingsView.svelte` | — | `settings` route; registers `settings.save` / `settings.back` |
| `src/views/settings/UpdateFlow.svelte` | — | headless; always mounted; listens `update:*` / `dlc:update` |
| `src/views/modals/ChangelogModal.svelte` | `{blocks: ChangelogBlock[], onclose: () => void}` | shown first after intro |
| `src/views/modals/RecoverShiftModal.svelte` | `{recovery: Recovery, onresolved: (r: RecoveryResult) => void}` | shown after changelog |
| `src/views/modals/closeFlow.ts` | — | `export function handleCloseRequest(): Promise<void>` — App calls `onCloseRequested()` on `close:requested`, which sends `close_ack()` and starts this |
| `src/views/ocr/OcrPreviewSheet.svelte` | `{candidates: OcrCandidate[], errors: string[], shifts: string[], onclose: (r: OcrSaveResult\|null) => void}` | opened by `openOcrImport()` exported from `src/views/ocr/ocrImport.ts`, which EntriesView's Import ▾ calls |
| `src/fx/fire/FireLayer.svelte` | `{running, elapsedSeconds, burst: number}` | lazy; TimerView mounts only when `lulz` on |

## 13. Planned (2.3) — not built yet

Nothing in this section exists in the code yet. It is the contract the plans
aim for, so the frontend and backend can be built against it; it moves into
§3–§10 as each piece ships. Design:
[V2_TIMESHEET_DAY_PLAN.md](V2_TIMESHEET_DAY_PLAN.md).

**2.1.4** — no API change. `WorkEntry` may carry extra keys from a newer
version; `delete_entry`'s `deleted` and `restore_entry(entry)` pass them
through untouched.

**Shapes (2.3)**

- `Settings` gains `employee_name`, `manager_name` (≤ 60, cleaned like
  `pet_name`; **shipped early**, see §8).
- The shift manager **shipped early** too: `get_job_shifts`,
  `rename_job_shift`, `set_job_shift_hidden`, `set_default_job_shift`,
  `reorder_job_shifts` (§5, §6.9a).

**Methods (2.3)**

| method | params | returns |
|---|---|---|
| `export_range(start, end, kind)` | `IsoDate`, `IsoDate`, `'xlsx'\|'csv'` | **Shipped early**, see §5 Import / export / OCR. `export_month` stays |
