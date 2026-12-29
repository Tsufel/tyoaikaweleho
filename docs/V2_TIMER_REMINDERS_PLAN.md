# Työaikaweleho v2.4 — Never forget the timer (design plan)

> Status: **built, not released** (2026-12-29). Listed in [BACKLOG.md](BACKLOG.md).
> Builds on breaks from [V2_ACCURATE_PAY_PLAN.md](V2_ACCURATE_PAY_PLAN.md).
> Bound by the "no nagging" non-goal in
> [V2_GAMIFICATION_PLAN.md](V2_GAMIFICATION_PLAN.md).

## Why

A forgotten timer is the most common way a timesheet goes wrong: nobody
pressed START in the morning, or STOP in the evening, or lunch was never taken
off. The app can only be looked at while its window is open, and it says
nothing when it's covered by another one.

## Goals / non-goals

**Goals**
- **Pause**: stop the clock for lunch; the paused time is saved as the shift's
  unpaid break.
- **Reminders** as Windows notifications: the timer is still running after N
  hours, a pause has gone on for an hour, no shift was started today.
- **Tray icon**: see the state, start, pause and stop without the window.
- **Start with Windows**, if turned on.
- Every one of them can be turned off. Each reminder comes once.

**Non-goals**
- Stopping or starting a shift by itself. The app only ever asks.
- Reminders while the app isn't running (no service, no scheduled task).
- Keeping when each pause was. Only the shift's total break is saved.
- New dependencies. The tray icon is the WinForms one pythonnet already gives.

## Pause

### Model
`session.json` gets an optional `"pauses": [[start, end], …]` in epoch
seconds (floats). The last pair's end is `null` while the shift is paused.
Epoch seconds so DST nights need no special case. An older version ignores the
key; a damaged list loses the bad pairs, never the shift.

`timer.py`:
- `clean_pauses(raw) -> list[list]`: pairs of finite numbers in order, not
  overlapping, `start <= end`, only the last may be open. Bad pairs dropped.
- `paused_seconds(pauses, start_epoch, end_epoch) -> float`: the overlap of
  every pause with `[start, end]`; an open one runs to the end. Clipping
  happens here, so moving the start later and back again loses nothing.
- `WorkTimer.start(job, start_time=None, pauses=None)`, `.pause(at)`,
  `.resume(at)` (`datetime`; both undo themselves and re-raise when
  session.json can't be written), `.pauses` (a copy), `.paused_since`
  (`datetime | None`).

### Rules
- **The clock shows worked time.** Elapsed time, the ring, the live earnings
  and the window title leave pauses out. A paused clock stands still.
- **The break saved** is the paused time to the nearest minute. With
  Settings → Automatic break on, the shift gets the longer of the two: the
  automatic one is the least the employer takes off. A pause that wins is a
  typed break (`break_auto` false), so later edits keep it. It's always at
  least a minute shorter than the shift.
- **Rounding on**: when the saved shift's length is a whole step, the pause is
  rounded to the nearest 15 minutes (so the paid time doesn't end up at 7 h 33
  min after all), unless that leaves nothing of the shift. "Keep exact" brings
  back the exact pause with the exact times.
- **Stopping while paused** ends the shift when the pause began, from every
  STOP (button, F5, tray, close). Paid time is the same either way, and
  "ended at 16:02" is truer than "worked till 21:00 with a 5-hour break". The
  result has `ended_at_pause: true` so the toast can say so.
- **Stop at…** takes the time as given; paused time before it is the break.
- **Moving the start** past the beginning of an open pause is refused
  (`invalid("time", …)`).
- **Recovery** keeps pauses. If the shift was paused, `suggested_end` is when
  the pause began (unless that's 24 h or more after the start).
- `long_shift`, `over_24h` and the badges go by the time on the clock, as
  before; while paused "now" is the start of the pause.

### API
- `timer_pause()` / `timer_resume()` → `ok(timer)`; `error not_running`,
  `error save_failed`. Pausing twice or resuming a running clock is `ok`.
- `TimerState` and `Recovery` get `pauses: [start_ms, end_ms | null][]`
  (epoch **milliseconds**, integers; `[]` when none or idle). Paused = the last
  end is `null`. The frontend does its own sums from this one list
  (`pausedMs(pauses, startMs, atMs)` in `lib/stores/timer.ts`).

### Screen
STOP stays the one centred bar. Under it, centred, a quiet **Pause** button;
while paused it reads **Resume** and is the accented one. The status pill says
"Paused", with "Paused since 11:30" on the status line, and the ring dims.
Pause/Resume is also in STOP's right-click menu, in the command palette and on
**F6**. The "Still working?" banner stays away while paused.

## Reminders

One `data.json` key, saved with the Save button like `break_rule`:

```json
"reminders": {"long": true, "long_hours": 10,
              "start": false, "start_time": "09:00", "start_days": [0,1,2,3,4]}
```

`long_hours` is a whole number 1–23; `start_days` are weekdays, Monday = 0,
unique and sorted, at least one while `start` is on. `long` is on by default,
`start` is off (the app can't know your hours). A hand-edited value that can't
be right reads as the default.

`webapp/reminders.py` is plain logic with no threads or clocks of its own:

```python
class Reminders:
    def due(self, now, clock, rules, has_shift_on) -> list[dict]
```

`clock` is `controller.clock()` (below) or `None` while idle; `has_shift_on(day)`
reads entries and is only called when the answer matters. Each dict is
`{"kind", "title", "text"}`.

| kind | when | once per |
|------|------|----------|
| `long` | running, not paused, `long` on, time on the clock ≥ `long_hours` | shift |
| `paused` | paused for 60 min or more, `long` on | pause |
| `start` | idle, `start` on, a chosen weekday, from `start_time` + 15 min to + 4 h, no shift dated today, no unfinished shift waiting | day |

- A shift whose start is moved is still the same shift for `long` only if it
  stays over the limit; moving the start so it drops below re-arms it.
- Turning a reminder on, or lowering the hours, when it's already due shows it
  at the next tick. That's what was asked for.
- What was shown is remembered in memory only. A restart may show it again.
- An error reading data.json skips the tick; it never ends the loop.
- Texts are facts and a way out, never guilt: "Still working? The timer has
  been running for 10 h (since 07:58)."

Clicking a notification opens the window.

## Tray icon

`webapp/tray.py`, WinForms `NotifyIcon`, created, changed and disposed on the
GUI thread only (`window.native.BeginInvoke`). Everything it does runs on a
worker thread; a GUI handler never takes the controller's lock, reads disk or
calls `evaluate_js`.

- **Icon**: the app's, with a green dot while running, amber while paused.
- **Tooltip** (≤ 63 characters): "3:12 · since 09:00 · Työaikaweleho",
  "Paused · 3:12 · …", or the app's name.
- **Left click / double click**: open the window.
- **Menu**: a state line (disabled) · Start shift / Pause or Resume, Stop and
  save · Open Työaikaweleho · Quit.
- **Start shift** starts now with the default job. An unfinished shift waiting
  for recovery opens the window instead.
- **Stop and save** is `timer_stop("tray")`: saved → a notification with the
  times and hours. Anything that needs an answer → open the window and emit
  `timer:stop-requested`, and the page runs its normal STOP.
- **Quit** closes the app for real; with a shift running it opens the window
  and asks the usual question.
- Tray actions emit `timer:changed` and, after a save, `data:changed`.
- The icon goes away with the process: disposed on quit, on update and when
  Windows or the installer closes the app. It never keeps the process alive.
- If it can't be made, the error is logged once and the app runs without it.

ui_prefs (saved at once): `tray_icon` (default **true**) and `close_to_tray`
(default **false**). With the icon off, a reminder shows it for as long as the
notification needs it.

**Close to tray**: with both on, the window's X hides the window and leaves the
app by the clock, running shift or not, with no question. The first time in
each run a notification says where it went. Windows shutdown, the installer,
the updater and Quit still close it. A second launch or a click on the icon
brings the window back where it was. Turning `tray_icon` off also stops
closing to the tray: a hidden window with no icon would be lost.

## Start with Windows

`webapp/autostart.py`: value `Tyoaikaweleho` under
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, `"<exe>" --tray`. Off by
default, written only when the user turns it on.

- `available()`: the packaged exe on Windows only. Otherwise Settings hides it.
- `is_on()`: the value starts this very exe, and Task Manager hasn't disabled
  it (`Explorer\StartupApproved\Run`: first byte odd = disabled).
- `set_on(bool)`: raises `OSError`. Turning on also clears Task Manager's
  "disabled" mark for this value; turning off deletes the value.
- The registry is the only truth: nothing about it in data.json, so moving
  data.json to another PC doesn't carry it along.
- The uninstaller deletes the value (`uninsdeletevalue`).

`main.py --tray` starts with the window hidden. With `tray_icon` off it starts
minimised instead, and with an unfinished shift to recover it opens normally:
that question has to be seen. If an instance is already running, `--tray`
leaves it alone.

The uninstaller asks to quit a running app first (`InitializeUninstall`).

API: `settings.autostart: {available, on}`; `set_autostart(on)` →
`saved(settings)` or `error save_failed`.

## Shared pieces

- `controller.clock() -> dict | None`: `{"start": datetime, "pauses": list,
  "job_shift": str}` for the running shift, without the lock or disk; replaces
  `running_start()`.
- `controller.timer_stop(source)` takes `"tray"`: confirms like `"button"`.
- Events: `timer:stop-requested` (no payload).
- `api._tray_action(name)` (Python only): `"start" | "pause" | "resume" |
  "stop"` → the controller's result, after emitting its events.
- `shell.notify(title, text)`, `shell.open_window()`, `shell.request_quit()`,
  `shell.prefs_changed(ui_prefs)` (called by the Api after any settings save).

## Data model changes

| Where | Key | Default |
|-------|-----|---------|
| session.json | `pauses` | absent |
| data.json | `reminders` | absent = defaults |
| data.json `ui_prefs` | `tray_icon`, `close_to_tray` | true, false |

## Migration

None. Missing keys read as the defaults and nothing is written until a save.
Version 2.2 ignores all of them; a shift paused in 2.4 and stopped in 2.2 is
saved without its break.

## Testing plan

- `timer.py`: pause/resume round trip through session.json, rollback on a
  write error, damaged lists, DST night, clipping.
- Controller: every stop path while paused and after; pause with the automatic
  break and with rounding; keep-exact; failed save keeps the pauses; recovery.
- Reminders: a table of times against `due`, once-only, re-arming.
- Autostart against a fake `winreg`. The real Run key is never touched.
- Tray: menu model, tooltip and action routing without WinForms; the real icon
  by hand.
- Frontend: elapsed sums with pauses, the button and its keys, Settings, mock.

## Implementation order

1. Pause and reminders in `timer.py`, `storage.py`, `controller.py`, `api.py`.
2. Tray, autostart, `--tray`, installer.
3. Types, mock, timer page, Settings.
4. Review, then a run of the real app.
