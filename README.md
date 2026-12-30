# Työaikaweleho

<p align="center">
  <img src="splash.png" width="420" alt="Työaikaweleho"/>
</p>

**Työaikaweleho** is a Windows desktop app for tracking shift work hours.
Start the timer when your shift begins, stop it when you finish — the app
logs every entry, calculates earnings, and exports a clean Excel timesheet
you can send straight to your employer.

<p align="center">
  <img src="toolbar.png" width="48" alt="icon"/>
  &nbsp;
  <a href="https://github.com/Tsufel/tyoaikaweleho/releases"><img alt="Download" src="https://img.shields.io/github/v/release/Tsufel/tyoaikaweleho?label=download&style=flat-square"></a>
  &nbsp;
  <img alt="Tests" src="https://github.com/Tsufel/tyoaikaweleho/actions/workflows/tests.yml/badge.svg">
</p>

---

## Features

- **Glassy UI** — frosted-glass panels, animated gradient background, light/dark themes, and an optional *Liquid glass* look with refraction and a specular rim
- **Animated timer ring** — fills toward your daily target with live hours and earnings; start now or at a chosen time
- **Stats** — hours and earnings per day, week or month, per-shift breakdown, averages
- **Achievements** — badges earned from your shift history, with a sheet to browse them from Stats
- **Work pet** *(off by default)* — a companion on the timer card that levels up with your lifetime hours and unlocks new looks (Cosmic, Neon, Gilded, Legend)
- **Lulz mode** *(off by default)* — your running shift catches fire, with an optional synthesized fire sound
- **Crash recovery** — unfinished shifts survive app restarts and can be recovered with an edited end time
- **Manual entries** — add, edit, delete (with undo) or edit times inline; pick dates from a calendar
- **Time off and time balance** — add holidays and sick days in advance, and see how far over or under your target you are *(balance off by default)*
- **Accurate pay** — pay rates that change from a date, unpaid breaks, and evening, Saturday and Sunday supplements
- **Reminders** — a nudge when the timer was forgotten, an icon by the clock, and optional start with Windows
- **English and Finnish** — switch in Settings → Appearance → Language; exports stay in English
- **Excel export** — Simple layout (PVM / Start / End / Total) or full EAS format
- **Excel import** — bulk-import from existing timesheets
- **Image OCR** *(optional DLC)* — import entries from a photo or screenshot using Windows' built-in OCR
- **Per-user shift list** — customise your own `shifts.txt`; add new shifts directly in Settings
- **Auto-update** — notifies you when a new release is on GitHub and installs it silently; check on demand from Settings → Check for updates
- **No admin required** — installs to `%LOCALAPPDATA%`

---

## Installation

1. Go to the [**Releases**](https://github.com/Tsufel/tyoaikaweleho/releases) page
2. Download `TyoaikawelehoSetup_x.x.x.exe`
3. Run the installer — no administrator rights needed
4. Launch from the Start Menu shortcut

> **Uninstall:** via *Apps & features* → you'll be asked whether to keep or delete your timesheet data

---

## Running from source

**Requirements:** Python 3.12+, Node.js 22 (npm 10), Windows 10+ with the
WebView2 runtime (built into Windows 11 and current Windows 10).

```bash
git clone https://github.com/Tsufel/tyoaikaweleho.git
cd tyoaikaweleho
pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
python main.py
```

`run.bat` does the same (installs what is missing, builds the frontend once).

The UI is a Vite + Svelte 5 + TypeScript app in `frontend/`, hosted by
[pywebview](https://pywebview.flowrl.com/) (WebView2). `python main.py` loads
the built `frontend/dist`.

### Development workflow

```bash
cd frontend
npm run dev                 # Vite dev server on http://localhost:5173/
```

- **Against the real Python backend:** in a second terminal run
  `python main.py --dev` (or `--dev http://localhost:5174/` for another port).
  The window loads the dev server with hot reload and DevTools enabled.
- **Browser only:** open `http://localhost:5173/?mock` for a mock API with
  sample data, handy for design work. Add flags to set up a scene, e.g.
  `?mock&empty&running=2`:

  | Flag | Effect |
  |------|--------|
  | `empty` | start with no shifts |
  | `running=H` / `recovery=H` | a shift running for H hours / one to recover (default 3) |
  | `failsave` | saving a shift fails with `save_failed` |
  | `update` | a newer app version is available (and announced) |
  | `certfail` | update checks and installs fail as a certificate error |
  | `changelog` | show the What's new dialog on start |
  | `dlc` | the Image OCR DLC is installed |
  | `glass`, `lulz`, `sound` | Liquid glass, Lulz, Lulz sound on |
  | `pet=familiar\|wizard`, `skin=<look>`, `petxp=H` | pet, its look, extra lifetime hours |
  | `nopethint` | the one-time pet offer was already answered |
  | `achnew` | every earned achievement unlocks anew |
  | `glassdebug` | dev server only: Liquid glass draws a test map |
- **Keep your real data safe:** set `WELEHO_DATA_DIR` to a scratch folder and
  the app reads/writes `data.json`, `shifts.txt`, `session.json`, backups and
  `error.log` there instead:

  ```powershell
  $env:WELEHO_DATA_DIR = "$env:TEMP\weleho-dev"; python main.py --dev
  ```

- `python main.py --smoke-test` starts hidden, waits for the UI to load and
  exits (0 on success); it always uses a temporary data folder unless
  `WELEHO_DATA_DIR` is set.

The Python ⇄ JS interface is documented in [`docs/V2_UI_API.md`](docs/V2_UI_API.md)
and mirrored in `frontend/src/lib/api/types.ts`; change both together.
[`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) has the checklist for adding an API
method and the checks CI runs.

---

## Project layout

```
main.py              entry point (--dev, --smoke-test)
version.py           app version + GitHub repo
storage.py           data.json persistence (atomic writes + .bak recovery)
timer.py             work timer + crash-recovery session file
utils.py             pure helpers (time parsing, app dir)
stats.py             hours/earnings summaries for the Stats view
excel_export.py      Excel export (Simple / Full layouts)
import_excel.py      Excel import
updater.py           auto-update check + verified installer download
achievements.py      achievements and pet level, derived from the entries
changelog.py         What's new text per release
image_ocr.py         Image OCR DLC source (published on the dlc branch)
webapp/
  app.py             pywebview window, close guard, theme, start-up
  api.py             js_api surface exposed to the frontend
  controller.py      all business flows (timer, entries, settings, ...)
  events.py          Python -> JS event pump
  win32.py           window placement, single instance, message boxes
services/
  dlc.py             secure DLC download / verify / install / remove
  net.py             HTTPS for updates and DLC (Windows certificate store)
scripts/             one-off asset tools (pet sprites and particles)
frontend/            Vite + Svelte 5 + TypeScript UI
  src/views/         timer, entries, stats, settings, OCR, modals
  src/fx/            gradient mesh, intro, Lulz fire
  src/lib/api/       typed bridge to webapp/api.py (+ mock for the browser)
  tests/             vitest suite
tests/               pytest suite (no display needed)
Tyoaikaweleho.spec   PyInstaller build definition
```

---

## Usage

### Timer

Pick the job/shift, then start now or at your default start time (or any
time from the picker). The ring fills toward your daily target and shows
elapsed time and earnings; stop to save the shift. Press **F5** to toggle
start/stop. Press **F6** to pause for a break and again to carry on: the
paused time is saved as the shift's unpaid break.

Settings can also remind you when a shift has been running for long, or when
it's time to start one, keep the app by the clock when you close the window,
and start it with Windows.

### Manual entries

Add a shift without the timer (**Ctrl+N**): type the date (e.g. `23.9.`) or
pick it from the calendar. Click any **Time In** / **Time Out** cell to edit it
inline; double-click a row, or press **Enter**/**F2** in the table, for the full
edit window. Deleting can be undone with **Ctrl+Z**.

### Stats

Choose a range and see hours and earnings per day, week or month, a per-shift
breakdown, average per day and your longest shift.

### Keyboard shortcuts

| Key | Action |
|-----|--------|
| F5 | Start / stop the timer |
| F6 | Pause / resume the timer |
| Ctrl+N | Add entry |
| Ctrl+E | Export to Excel |
| Ctrl+I | Import menu |
| Del | Delete the selected entry (in the table) |
| Ctrl+Z | Undo delete |
| Ctrl+, | Settings |
| Ctrl+S / Esc | Save settings / back |
| PgUp / PgDn, Ctrl+← / → | Previous / next month |
| Ctrl+Home | Current month |

### Importing from Excel

Use **Import → From Excel…** (Ctrl+I) to load entries from a previous timesheet.
Both Simple (`date | time_in | time_out`) and EAS (`date | shift | time_in | time_out`) formats are detected automatically. Duplicates are skipped. The message after an import has **Undo import**, which removes the shifts it added.

### Exporting to Excel

Click **Export** (Ctrl+E).
The format is set in **Settings → Output**:

| Format | Layout |
|--------|--------|
| **Simple** | PVM / Start / End / Total (h) — clean format for standard submissions |
| **Full** | EAS layout with employee/manager signature rows and pay calculations |

Optionally include a **Rate** and **Earned** section with *Include pay* in Settings. It adds pay to Simple timesheets and CSV files; the Full timesheet always shows pay.

### Settings

Settings open inside the main window (Ctrl+,). **Save** with Ctrl+S, go
back with Esc.

| Setting | Description |
|---------|-------------|
| Check for updates | Manually check GitHub for a newer app (and DLC) version |
| Default start time | Pre-fills the ⏰ button (e.g. `09:30`) |
| Pay rate (€/hr) | Used for the earnings display and optional export |
| Default job / shift | Applied automatically when the timer starts |
| Add new shift | Type a name and click **+ Add** to append it to your shift list |
| Edit shifts.txt → | Opens the shift file in Notepad for bulk editing |
| Output format | Simple or Full |
| Include pay | Adds the rate and earnings to Simple timesheets and CSV files; the Full timesheet always shows pay |
| Appearance | System / Light / Dark theme |
| Language | English or Suomi |
| Daily target | Hours that fill the timer ring |
| Liquid glass | iOS-style glass look with refraction, off by default |
| Reduce effects | Tones animations down (also follows Windows' reduced motion) |
| Lulz | Fire effects around the running timer, off by default |
| Lulz sound | Synthesized fire sound while Lulz is on, off by default |
| Pet | Off, Familiar or Wizard companion on the timer card; pick its look on the pet sheet |
| Pet name | Up to 24 characters; empty uses the default name |

---

## Customising your shift list

Shift options are stored in `shifts.txt` next to the app (or next to `main.py` when running from source). One shift per line. The file is created automatically on first run with sensible defaults:

```
Sales
Support
Warehouse
Sales/Support
Training
Onboarding
```

You can add shifts directly in **Settings**, or open the file in Notepad from there for bulk editing. The file is gitignored so every user keeps their own personal list.

---

## Image OCR DLC *(optional)*

Allows importing shift entries from a photo or screenshot of a printed timesheet.

**To install:** open **Settings → DLC Store → ⬇ Install Image OCR**.
The app downloads `image_ocr.py` from the `dlc` branch and **Import → From image (OCR)…** becomes available straight away. Detected rows open in a preview sheet where you can fix and pick them before importing.

Uses **Windows built-in OCR** — no Tesseract, no admin rights, no extra download.
For best results with Finnish timesheets, ensure Finnish is added in
*Windows Settings → Time & Language → Language*.

If a newer DLC version is published, Settings → DLC Store shows a
**Update to vX.Y.Z** button. Clicking it re-downloads `image_ocr.py` and
reloads it.

DLC downloads are verified: the app checks the file's SHA-256 against the
hash published in `dlc_version.txt` and refuses mismatched downloads, and any
download when no hash is published. Run from source, the app uses the
`image_ocr.py` in the folder and never installs or removes it.

### Releasing a new DLC version (developers)

1. Bump `__version__` in `image_ocr.py`
2. Update `dlc_version.txt` to `<version> <sha256>` on one line, e.g.:
   ```bash
   python -c "import hashlib;print('1.2.0', hashlib.sha256(open('image_ocr.py','rb').read()).hexdigest())" > dlc_version.txt
   ```
3. Commit and push both files to the `dlc` branch:
   ```bash
   git checkout dlc
   git add image_ocr.py dlc_version.txt
   git commit -m "Bump Image OCR DLC to vX.Y.Z"
   git push origin dlc
   git checkout main
   ```

Existing users with the DLC installed see the update button on their next launch.

---

## Building the installer

**Prerequisites (developer machine only):**

| Tool | Notes |
|------|-------|
| Python 3.12+ | with pip |
| Node.js 22 | npm 10, for the frontend build |
| [Inno Setup 6](https://jrsoftware.org/isdl.php) | free, ~5 MB |

```batch
REM 1. python scriptsump_version.py X.Y.Z  (then write the notes in changelog.py)
REM 2. Run the build script
build.bat
REM → produces Output\TyoaikawelehoSetup_x.x.x.exe
```

The script automatically:
1. Installs the Python requirements and PyInstaller
2. Generates `icon.ico` from `toolbar.png`
3. Builds the frontend (`npm ci && npm run build` into `frontend/dist`)
4. Builds a one-directory bundle with `pyinstaller --noconfirm Tyoaikaweleho.spec`
5. Compiles the Inno Setup installer (which also installs the WebView2 runtime if missing)

To check a bundle without installing it: `dist\Tyoaikaweleho\Tyoaikaweleho.exe --smoke-test`.

**Releasing:**
1. `python scripts/bump_version.py X.Y.Z` sets the version in `version.py`,
   `frontend/package.json` and `frontend/package-lock.json`, and adds an empty
   `X.Y.Z` entry to `changelog.py`
2. Write the release notes in that entry (the tests fail while it is empty).
   `python scripts/release_notes.py` shows them as they will appear on GitHub
3. Commit, then push a tag: `git tag vX.Y.Z && git push origin vX.Y.Z`

`python scripts/bump_version.py --check` lists the version in every place it
is written. The **Release** workflow (`.github/workflows/release.yml`) runs the
tests, checks the tag and every version file agree, builds the installer and
publishes a GitHub release with the `changelog.py` notes and
`TyoaikawelehoSetup_X.Y.Z.exe` and its `.sha256` checksum attached. `build.bat` is for local builds only.

Installed copies of the app detect the new release on next launch and offer to update silently. The updater only accepts release assets from this repository over HTTPS, and verifies the installer's SHA-256 when a `.sha256` asset is published.

---

## Running tests

```batch
pip install -r requirements-dev.txt
ruff check .
pytest --cov                # coverage report; fails under the floor in pyproject.toml

cd frontend
npm run check
npm test
```

The pytest suite covers storage (incl. atomic writes & corruption recovery), timer, the webapp controller and API contract, stats, updater URL/checksum validation, DLC verification, Excel import/export and time parsing; the vitest suite covers the frontend logic, stores and components.
Tests never touch the network or your real data: outside connections are
blocked (mark a test `network` to allow them) and data goes to temp folders.

GitHub Actions runs ruff, pytest with coverage, the frontend checks and tests,
and a `--smoke-test` of the built app on every push to any branch and on pull
requests to `main`.

---

## Tech stack

| Layer | Library |
|-------|---------|
| Window | [pywebview](https://pywebview.flowrl.com/) (Edge WebView2) |
| UI | [Svelte 5](https://svelte.dev/) + TypeScript, built with [Vite](https://vite.dev/); charts with [d3-scale/d3-shape](https://d3js.org/) |
| Excel | [openpyxl](https://openpyxl.readthedocs.io/) |
| OCR | [winocr](https://pypi.org/project/winocr/) (Windows built-in) |
| Images | [Pillow](https://pillow.readthedocs.io/) |
| Packaging | [PyInstaller](https://pyinstaller.org/) + [Inno Setup 6](https://jrsoftware.org/isdl.php) |
| Tests | [pytest](https://pytest.org/), [Vitest](https://vitest.dev/) |

---

## License

MIT — see [LICENSE](LICENSE)
