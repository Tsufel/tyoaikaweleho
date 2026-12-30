"""Finnish texts: {English: Finnish}, one dict per part of the app. The key is
the English exactly as in the code, {placeholders} included; the Finnish uses
the same placeholders, in any order. A text in two parts needs the same
Finnish in both. tests/test_i18n.py checks all of this.

Words and tone: docs/V2_FINNISH_PLAN.md."""

# more than one module
SHARED = {
    "The Image OCR DLC is not installed.": "Image OCR -lisäosaa ei ole asennettu.",
    "Not a valid month.": "Kuukausi ei kelpaa.",
    "Paused · {what}": "Tauolla · {what}",
}

# webapp/app.py, tray.py, reminders.py, win32.py, autostart.py, main.py:
# notifications, the tray menu, the window title, message boxes
SHELL = {
    "Tyoaikaweleho is already running.": "Työaikaweleho on jo käynnissä.",
    "Työaikaweleho needs the Microsoft Edge WebView2 Runtime, which was not found on this "
    "PC.\n\nInstall the Evergreen WebView2 Runtime from:\n{url}\n\nthen start Työaikaweleho "
    "again.":
        "Työaikaweleho tarvitsee Microsoft Edge WebView2 Runtimen, eikä sitä löytynyt tältä "
        "tietokoneelta.\n\nAsenna Evergreen WebView2 Runtime osoitteesta:\n{url}\n\nja "
        "käynnistä Työaikaweleho sitten uudelleen.",
    "The app's user interface is missing:\n{url}": "Sovelluksen käyttöliittymä puuttuu:\n{url}",
    "Still open in the tray": "Yhä auki ilmaisinalueella",
    "Click the icon to bring the window back. If you can't see it, click the ^ arrow by the "
    "clock. Quit is in its menu.":
        "Tuo ikkuna takaisin napsauttamalla kuvaketta. Jos se ei näy, napsauta kellon vieressä "
        "olevaa ^-nuolta. Sovelluksen voit sulkea kuvakkeen valikosta.",
    "Only the installed app can start with Windows.":
        "Vain asennettu sovellus voi käynnistyä Windowsin mukana.",
    "The shift started {duration} ago ({since}), breaks included.":
        "Vuoron alusta on kulunut {duration} tauot mukaan lukien (alkoi {since}).",
    "The timer has been running for {duration} (since {since}).":
        "Ajastin on ollut käynnissä {duration} (alkoi {since}).",
    "Still working?": "Vieläkö töissä?",
    "Still on a break?": "Vieläkö tauolla?",
    "The shift has been paused for {duration} (since {since}). Stopping it now ends it there.":
        "Vuoro on ollut tauolla {duration} (tauko alkoi {since}). Jos lopetat vuoron nyt, "
        "se päättyy tauon alkuun.",
    "The timer isn't running and no shift is saved for today.":
        "Ajastin ei ole käynnissä, eikä tälle päivälle ole tallennettu vuoroa.",
    "The timer isn't running and no shift is saved for {weekday}.":
        "Ajastin ei ole käynnissä, eikä {weekday} ole yhtään tallennettua vuoroa.",
    "Started work?": "Joko aloitit työt?",
    "{worked} · since {time}": "{worked} · alkoi {time}",
    "Paused {pause} · {worked} · since {time}": "Tauko {pause} · {worked} · alkoi {time}",
    "Open {app}": "Avaa {app}",
    "Quit": "Sulje sovellus",
    "No shift running": "Ei vuoroa käynnissä",
    "Start shift": "Aloita vuoro",
    "Stop and save": "Lopeta ja tallenna",
    "Resume": "Jatka",
    "Pause": "Tauko",
    "Shift saved": "Vuoro tallennettu",
    "Nothing saved": "Mitään ei tallennettu",
    "It ended when the pause began.": "Se päättyi tauon alkuun.",
    "The clocks went back, so it goes by clock time.":
        "Kelloja siirrettiin taaksepäin, joten vuoro on kellonaikojen mukainen.",
    "The clocks went forward, so it goes by clock time.":
        "Kelloja siirrettiin eteenpäin, joten vuoro on kellonaikojen mukainen.",
    "It overlaps another entry.": "Se menee päällekkäin toisen vuoron kanssa.",
    "The shift was discarded.": "Vuoro hylättiin.",
    "Shift not saved": "Vuoroa ei tallennettu",
    "That didn't work": "Ei onnistunut",
    "Something went wrong.": "Jokin meni vikaan.",
}

# webapp/controller.py, api.py, results.py: messages and questions
CONTROLLER = {
    "Things changed in the meantime — please try again.":
        "Tiedot muuttuivat sillä välin — yritä uudelleen.",
    "Excel workbooks (*.xlsx;*.xlsm)": "Excelin työkirjat (*.xlsx;*.xlsm)",
    "All files (*.*)": "Kaikki tiedostot (*.*)",
    "Excel workbook (*.xlsx)": "Excelin työkirja (*.xlsx)",
    "CSV for Excel (*.csv)": "CSV Excelille (*.csv)",
    "Text file (*.txt)": "Tekstitiedosto (*.txt)",
    "Image files (*.png;*.jpg;*.jpeg;*.bmp;*.tiff;*.tif;*.webp)":
        "Kuvatiedostot (*.png;*.jpg;*.jpeg;*.bmp;*.tiff;*.tif;*.webp)",
    "Unknown appearance mode.": "Tuntematon ulkoasu.",
    "Nothing has been exported yet.": "Vientejä ei ole vielä tehty.",
    "Unexpected error: {error}": "Odottamaton virhe: {error}",
    "Could not open:\n{path}\n\n{error}": "Avaaminen ei onnistunut:\n{path}\n\n{error}",
    "Could not save the error log:\n{path}\n\n{error}":
        "Virhelokia ei voitu tallentaa:\n{path}\n\n{error}",
    "No copy of the error log has been saved yet.":
        "Virhelokista ei ole vielä tallennettu kopiota.",
    "Could not open the folder:\n\n{error}": "Kansiota ei voitu avata:\n\n{error}",
    "The folder is gone:\n{folder}": "Kansiota ei enää ole:\n{folder}",
    "Unknown tray action.": "Tuntematon ilmaisinalueen toiminto.",
    "The computer's clock shows {now}, which is before the shift started ({start}), so nothing "
    "was saved and the timer is still on. Set the clock right or change the start time, then "
    "stop again.":
        "Tietokoneen kello näyttää {now}, mutta vuoro alkoi vasta {start}. Mitään ei "
        "tallennettu, ja ajastin käy yhä. Korjaa kello tai muuta aloitusaikaa ja lopeta vuoro "
        "sitten.",
    "The computer's clock shows {now}, which is before the shift started ({start}), so the shift "
    "was not paused and the timer is still on. Set the clock right or change the start time, then "
    "pause again.":
        "Tietokoneen kello näyttää {now}, mutta vuoro alkoi vasta {start}. Taukoa ei "
        "aloitettu, ja ajastin käy yhä. Korjaa kello tai muuta aloitusaikaa ja aloita tauko "
        "sitten.",
    "Close any program that may be locking data.json and try again.":
        "Sulje ohjelmat, jotka voivat lukita data.json-tiedoston, ja yritä uudelleen.",
    "Close any program that may be locking data.json and press STOP again.":
        "Sulje ohjelmat, jotka voivat lukita data.json-tiedoston, ja paina LOPETA uudelleen.",
    "Close any program that may be locking data.json and press Save again.":
        "Sulje ohjelmat, jotka voivat lukita data.json-tiedoston, ja paina Tallenna uudelleen.",
    "Close any program that may be locking data.json and try again, or resume the shift for now.":
        "Sulje ohjelmat, jotka voivat lukita data.json-tiedoston, ja yritä uudelleen, tai jatka "
        "vuoroa toistaiseksi.",
    "Close any program that may be locking data.json.":
        "Sulje ohjelmat, jotka voivat lukita data.json-tiedoston.",
    "Close any program using data.json and try again.":
        "Sulje ohjelmat, jotka käyttävät data.json-tiedostoa, ja yritä uudelleen.",
    "The balance needs a date to count from (e.g. 1.1.2027).":
        "Anna päivä, josta saldo lasketaan (esim. 1.1.2027).",
    "The balance can count from 1.1.2000 at the earliest.":
        "Saldoa voi laskea aikaisintaan 1.1.2000 alkaen.",
    "Hours per day must be more than 0 and at most 24.":
        "Päivän tuntien pitää olla yli 0 ja enintään 24.",
    "Choose at least one workday.": "Valitse vähintään yksi työpäivä.",
    "The starting balance can be at most 1000 hours either way.":
        "Alkusaldo voi olla enintään 1000 tuntia plussaa tai miinusta.",
    "Give each supplement a name of at most {max} characters, with no control characters.":
        "Anna jokaiselle palkanlisälle nimi, jossa on enintään {max} merkkiä eikä "
        "ohjausmerkkejä.",
    "Choose at least one day.": "Valitse vähintään yksi päivä.",
    "The start must be a time like 18:00.": "Anna alkamisaika muodossa 18:00.",
    "The end must be a time like 22:00.": "Anna päättymisaika muodossa 22:00.",
    "The amount must be more than 0, and at most {eur} € an hour or {percent} %.":
        "Määrän pitää olla yli 0 ja enintään {eur} € tunnissa tai {percent} %.",
    "Give the first day it applies (e.g. 1.1.2027).":
        "Anna ensimmäinen päivä, jona lisä on voimassa (esim. 1.1.2027).",
    "The last day must be a date, and not before the first.":
        "Viimeisen päivän pitää olla päivämäärä, eikä se voi olla ennen ensimmäistä.",
    "The supplements could not be read.": "Palkanlisiä ei voitu lukea.",
    "There can be at most {max} supplements.": "Palkanlisiä voi olla enintään {max}.",
    "Start the shift now, or from {time} today ({date})?":
        "Aloitetaanko vuoro nyt, vai merkitäänkö se alkaneeksi tänään klo {time} ({date})?",
    "Start the shift now, or from {time} yesterday ({date})?":
        "Aloitetaanko vuoro nyt, vai merkitäänkö se alkaneeksi eilen klo {time} ({date})?",
    "From today {time}": "Tänään klo {time} alkaen",
    "From yesterday {time}": "Eilen klo {time} alkaen",
    "This shift overlaps another entry:": "Vuoro menee päällekkäin toisen vuoron kanssa:",
    "This shift overlaps {n} other entries:": "Vuoro menee päällekkäin {n} muun vuoron kanssa:",
    "Time off can be planned at most {n} years ahead. Check the year.":
        "Poissaolon voi merkitä enintään {n} vuotta etukäteen. Tarkista vuosi.",
    "Time off can start at most {n} years back. Check the year.":
        "Poissaolo voi alkaa enintään {n} vuotta sitten. Tarkista vuosi.",
    "Time off can be at most {n} days at a time.":
        "Poissaolo voi kestää enintään {n} päivää kerrallaan.",
    "Imported {n} entry.": "Tuotu {n} vuoro.",
    "Imported {n} entries.": "Tuotu {n} vuoroa.",
    "Imported {n} entry from 1 file.": "Tuotu {n} vuoro 1 tiedostosta.",
    "Imported {n} entries from 1 file.": "Tuotu {n} vuoroa 1 tiedostosta.",
    "Imported {n} entry from {files} files.": "Tuotu {n} vuoro {files} tiedostosta.",
    "Imported {n} entries from {files} files.": "Tuotu {n} vuoroa {files} tiedostosta.",
    "{n} duplicate skipped.": "{n} kaksoiskappale ohitettu.",
    "{n} duplicates skipped.": "{n} kaksoiskappaletta ohitettu.",
    "{n} row(s) had no date or start time and were skipped.":
        "Ohitettu ilman päivää tai aloitusaikaa olevat rivit: {n}.",
    "No timesheet entries could be detected in the image(s).":
        "Kuvista ei tunnistettu yhtään tuntilistan vuoroa.",
    "Errors:": "Virheet:",
    "{file}: this isn't an .xlsx workbook. Open it in Excel and save it as .xlsx first.":
        "{file}: tämä ei ole .xlsx-työkirja. Avaa se ensin Excelissä ja tallenna se "
        ".xlsx-muodossa.",
    "{file}: could not read the start time on row {rows}. That row was left out.":
        "{file}: aloitusaikaa ei voitu lukea riviltä {rows}. Rivi jätettiin pois.",
    "{file}: could not read the start times on rows {rows}. Those rows were left out.":
        "{file}: aloitusaikoja ei voitu lukea riveiltä {rows}. Rivit jätettiin pois.",
    "{file}: could not read the end time on row {rows}. That shift was imported without an end.":
        "{file}: lopetusaikaa ei voitu lukea riviltä {rows}. Vuoro tuotiin ilman lopetusta.",
    "{file}: could not read the end times on rows {rows}. Those shifts were imported without an "
    "end.":
        "{file}: lopetusaikoja ei voitu lukea riveiltä {rows}. Vuorot tuotiin ilman lopetusta.",
    "{file}: could not use the break on row {rows}. That shift was imported with no break.":
        "{file}: tauko ei kelvannut rivillä {rows}. Vuoro tuotiin ilman taukoa.",
    "{file}: could not use the break on rows {rows}. Those shifts were imported with no break.":
        "{file}: tauko ei kelvannut riveillä {rows}. Vuorot tuotiin ilman taukoa.",
    "{file}: found dates, but the start times weren't readable times (e.g. 9:30 or 9.30).":
        "{file}: päivät löytyivät, mutta aloitusaikoja ei voitu lukea kellonajoiksi (esim. 9:30 "
        "tai 9.30).",
    "No timesheet rows found in {file}: dates go in column A, times in B/C (or C/D with a shift "
    "in B).":
        "Tiedostosta {file} ei löytynyt tuntilistan rivejä: päivien paikka on sarake A ja "
        "kellonaikojen B/C (tai C/D, jos vuoro on sarakkeessa B).",
    "That import can no longer be undone.": "Tuontia ei voi enää kumota.",
    "The import could not be undone:": "Tuontia ei voitu kumota:",
    "Removed {n} imported shift.": "Poistettu {n} tuotu vuoro.",
    "Removed {n} imported shifts.": "Poistettu {n} tuotua vuoroa.",
    "{n} was edited since and stays.": "{n} vuoro on muokattu sen jälkeen, joten se jätettiin.",
    "{n} were edited since and stay.": "{n} vuoroa on muokattu sen jälkeen, joten ne jätettiin.",
    "The shift you started on {date} is still open in the timer, so it isn't in the file.":
        "Ajastimessa on yhä kesken {date} aloitettu vuoro, joten se ei ole tiedostossa.",
    "That entry no longer exists.": "Vuoroa ei enää ole.",
    "That is not a saved entry.": "Tämä ei ole tallennettu vuoro.",
    "Long shift": "Pitkä vuoro",
    "{time_in}–{time_out} is {duration} (ending the next day).\n\nSave it anyway?":
        "{time_in}–{time_out} on {duration} (päättyy seuraavana päivänä).\n\nTallennetaanko "
        "silti?",
    "{time_in}–{time_out} is {duration}.\n\nSave it anyway?":
        "{time_in}–{time_out} on {duration}.\n\nTallennetaanko silti?",
    "Save anyway": "Tallenna silti",
    "Go back": "Takaisin",
    "Cancel": "Peruuta",
    "Yes": "Kyllä",
    "No": "Ei",
    "Delete": "Poista",
    "Remove": "Poista",
    "Discard": "Hylkää",
    "Restore": "Palauta",
    "Overlapping shift": "Päällekkäinen vuoro",
    "• and {n} more": "• ja {n} muuta",
    "Both would count on the timesheet. Save it anyway?":
        "Molemmat laskettaisiin tuntilistaan. Tallennetaanko silti?",
    "Start that far back?": "Aloitetaanko vuoro noin varhain?",
    "It's {now} now. Starting from {time} today puts {duration} on the timer straight away.":
        "Kello on nyt {now}. Jos vuoro alkoi tänään klo {time}, ajastimessa on heti {duration}.",
    "It's {now} now. Starting from {time} yesterday puts {duration} on the timer straight away.":
        "Kello on nyt {now}. Jos vuoro alkoi eilen klo {time}, ajastimessa on heti {duration}.",
    "Start now ({time})": "Aloita nyt ({time})",
    "Start time hasn't come yet": "Aloitusaika on vielä edessä",
    "It's {now} now, so the next {time} is still ahead.":
        "Kello on nyt {now}, joten seuraava {time} on vielä edessä.",
    "Move the start that far back?": "Siirretäänkö aloitus noin varhaiseksi?",
    "It's {now} now. Starting from {time} today puts {duration} on the timer.":
        "Kello on nyt {now}. Jos vuoro alkoi tänään klo {time}, ajastimessa on {duration}.",
    "It's {now} now. Starting from {time} yesterday puts {duration} on the timer.":
        "Kello on nyt {now}. Jos vuoro alkoi eilen klo {time}, ajastimessa on {duration}.",
    "Keep {time}": "Pidä {time}",
    "The shift could not be started:": "Vuoroa ei voitu aloittaa:",
    "Unknown start mode.": "Tuntematon aloitustapa.",
    "A shift is already running.": "Vuoro on jo käynnissä.",
    "No shift is running.": "Vuoroa ei ole käynnissä.",
    "An unfinished shift from last time needs to be saved, resumed or discarded first.":
        "Viime kerralta jäi keskeneräinen vuoro. Tallenna se, jatka sitä tai hylkää se ensin.",
    "Shift still running": "Vuoro on yhä käynnissä",
    "A shift is paused (started {start}, paused since {since}).":
        "Vuoro on tauolla (alkoi klo {start}, tauolla klo {since} alkaen).",
    "A shift is running (started {start}, {duration} ago).":
        "Vuoro on käynnissä (alkoi klo {start}, kulunut {duration}).",
    "Stop, save & close  →  save the shift, then close":
        "Lopeta, tallenna ja sulje  →  vuoro tallennetaan ja sovellus sulkeutuu",
    "Close anyway  →  the shift will be recovered on next open":
        "Sulje silti  →  vuoro palautetaan, kun avaat sovelluksen",
    "Stay open  →  keep it paused": "Pidä auki  →  vuoro pysyy tauolla",
    "Stay open  →  keep working": "Pidä auki  →  jatka töitä",
    "Stop, save & close": "Lopeta, tallenna ja sulje",
    "Close anyway": "Sulje silti",
    "Stay open": "Pidä auki",
    "Stop shift?": "Lopetetaanko vuoro?",
    "Stop the shift started at {start} and save it? It ends at {end}, when it was paused.":
        "Lopetetaanko klo {start} alkanut vuoro ja tallennetaanko se? Se päättyy klo {end}, "
        "jolloin tauko alkoi.",
    "Stop the shift started at {start} ({duration} ago) and save it?":
        "Lopetetaanko klo {start} alkanut vuoro (kulunut {duration}) ja tallennetaanko se?",
    "Shift over 24 hours": "Vuoro yli 24 tuntia",
    "This shift started {start} and was paused after {duration}, longer than one entry can hold.":
        "Vuoro alkoi {start}, ja ennen taukoa sitä ehti kertyä {duration}. Se on enemmän kuin "
        "yhteen vuoroon mahtuu.",
    "This shift has been running for {duration} (since {start}), longer than one entry can hold.":
        "Vuoro on ollut käynnissä {duration} (alkoi {start}). Se on enemmän kuin yhteen vuoroon "
        "mahtuu.",
    "Save it ending at the 8-hour mark ({time}) and fix the end time in the table, or discard "
    "it?":
        "Tallennetaanko vuoro niin, että se päättyy 8 tunnin kohdalla ({time}), vai hylätäänkö "
        "se? Lopetusajan voit korjata taulukossa.",
    "This shift started {start} and was paused after {duration}.\n\nStop and save it?\n\nNo "
    "keeps it paused.":
        "Vuoro alkoi {start}, ja ennen taukoa sitä ehti kertyä {duration}.\n\nLopetetaanko ja "
        "tallennetaanko se?\n\nJos valitset Ei, vuoro pysyy tauolla.",
    "This shift has been running for {duration} (since {start}).\n\nStop and save it?\n\nNo "
    "keeps the timer running.":
        "Vuoro on ollut käynnissä {duration} (alkoi {start}).\n\nLopetetaanko ja tallennetaanko "
        "se?\n\nJos valitset Ei, ajastin jatkaa.",
    "Save until {time}": "Tallenna klo {time} asti",
    "Keep paused": "Pidä tauolla",
    "Keep running": "Jatka vuoroa",
    "The shift could not be saved and is still running.":
        "Vuoroa ei voitu tallentaa, ja se on yhä käynnissä.",
    "The shift could not be saved:": "Vuoroa ei voitu tallentaa:",
    "The shift could not be paused:": "Vuoroa ei voitu laittaa tauolle:",
    "The shift could not be resumed:": "Vuoroa ei voitu jatkaa:",
    "Shift under a minute — not saved": "Vuoro alle minuutin — ei tallennettu",
    "Shift discarded": "Vuoro hylätty",
    "Discard shift": "Hylkää vuoro",
    "Discard this shift? It will not be saved.": "Hylätäänkö vuoro? Sitä ei tallenneta.",
    "Unknown recovery action.": "Tuntematon palautustoiminto.",
    "End time must be a valid time (e.g. 17:00).":
        "Anna lopetusaika muodossa hh:mm (esim. 17:00).",
    "End time must be after the start ({time}).":
        "Lopetusajan pitää olla aloituksen ({time}) jälkeen.",
    "{time} hasn't come yet (it's {now} now).": "{time} on vielä edessä (kello on nyt {now}).",
    "Start time must be a valid time (e.g. 09:30).":
        "Aloitusajan pitää olla kellonaika (esim. 09:30).",
    "The shift was paused at {time}, so it has to start before that.":
        "Vuoro jäi tauolle klo {time}, joten sen pitää alkaa ennen sitä.",
    "The {n} min break doesn't fit in a {duration} shift. Shorten the break first.":
        "{n} min tauko ei mahdu vuoroon, jonka pituus on {duration}. Lyhennä ensin taukoa.",
    "Break must be whole minutes (e.g. 30).": "Anna tauko täysinä minuutteina (esim. 30).",
    "Add an end time to save a break.": "Lisää lopetusaika, niin tauon voi tallentaa.",
    "The break must be shorter than the shift.": "Tauon pitää olla vuoroa lyhyempi.",
    "Enter the date as YYYY-MM-DD or D.M.YYYY (e.g. 2026-09-23 or 23.9.2026).":
        "Anna päivä muodossa VVVV-KK-PP tai P.K.VVVV (esim. 2026-09-23 tai 23.9.2026).",
    "Time In must be a valid time (e.g. 09:30).":
        "Aloituksen pitää olla kellonaika (esim. 09:30).",
    "Time Out must be a valid time (e.g. 17:00).":
        "Lopetuksen pitää olla kellonaika (esim. 17:00).",
    "The entry could not be saved:": "Vuoroa ei voitu tallentaa:",
    "The entries could not be saved:": "Vuoroja ei voitu tallentaa:",
    "Only Time In and Time Out can be edited here.":
        "Tässä voi muokata vain aloitusta ja lopetusta.",
    "Invalid time, not saved": "Virheellinen aika, ei tallennettu",
    "The change could not be saved:": "Muutosta ei voitu tallentaa:",
    "Delete entry": "Poista vuoro",
    "Delete the shift {shift}?": "Poistetaanko vuoro {shift}?",
    "The entry could not be deleted:": "Vuoroa ei voitu poistaa:",
    "Deleted the shift {shift}.": "Poistettu: {shift}.",
    "The entry could not be restored:": "Vuoroa ei voitu palauttaa:",
    "Restored the shift {shift}.": "Palautettu: {shift}.",
    "That shift was changed again since, so the earlier change was not undone.":
        "Vuoroa on muutettu sen jälkeen, joten aiempaa muutosta ei kumottu.",
    "The change could not be undone:": "Muutosta ei voitu kumota:",
    "Undid the change to the shift {shift}.": "Vuoron muutos kumottu: {shift}.",
    "Default start time must be a valid time (e.g. 09:30).":
        "Oletusaloitusajan pitää olla kellonaika (esim. 09:30).",
    "Give each pay rate a date of its own and a positive number (e.g. 20 or 20,50).":
        "Anna jokaiselle tuntipalkalle oma päivä ja positiivinen luku (esim. 20 tai 20,50).",
    "Pay rate must be a positive number (e.g. 20 or 20,50).":
        "Tuntipalkan pitää olla positiivinen luku (esim. 20 tai 20,50).",
    "Export format must be Simple or Full.": "Tuntematon vientimuoto.",
    "Names can't contain control characters.": "Nimissä ei voi olla ohjausmerkkejä.",
    "Keep names to at most {max} characters.": "Nimissä voi olla enintään {max} merkkiä.",
    "Rounding must be up, down or to the nearest 15, 30 or 60 minutes.":
        "Pyöristyksen pitää olla ylös, alas tai lähimpään 15, 30 tai 60 minuuttiin.",
    "The break must be 1 to {max} minutes and shorter than the shift it's for.":
        "Tauon pitää olla 1–{max} minuuttia ja vuoroa lyhyempi.",
    "The reminder time must be a time like 09:00.":
        "Muistutuksen kellonajan pitää olla muotoa 09:00.",
    "Choose at least one day for the reminder.": "Valitse muistutukselle vähintään yksi päivä.",
    "Remind after a whole number of hours, 1 to 23.":
        "Muistutuksen tuntien pitää olla kokonaisluku 1–23.",
    "The time balance could not be read.": "Saldoa ei voitu lukea.",
    "Settings could not be written:": "Asetuksia ei voitu tallentaa:",
    "Daily target must be between 1 and 24 hours.": "Päivätavoitteen pitää olla 1–24 tuntia.",
    "Pet names can't contain control characters.": "Lemmikin nimessä ei voi olla ohjausmerkkejä.",
    "Give your pet a name of at most 24 characters.":
        "Anna lemmikille nimi, jossa on enintään 24 merkkiä.",
    "Start with Windows can only be on or off.":
        "Windowsin mukana käynnistyminen voi olla vain päällä tai pois.",
    "Start with Windows only works in the installed app.":
        "Windowsin mukana käynnistyminen toimii vain asennetussa sovelluksessa.",
    "Start with Windows could not be changed:":
        "Windowsin mukana käynnistymistä ei voitu muuttaa:",
    "Enter a shift name.": "Anna vuorotyypin nimi.",
    "'{name}' is already in the shift list.": "”{name}” on jo vuorotyyppien listalla.",
    "'{name}' isn't in the shift list any more.": "”{name}” ei ole enää vuorotyyppien listalla.",
    "The shift list could not be written:": "Vuorotyyppien listaa ei voitu tallentaa:",
    "Rename": "Nimeä uudelleen",
    "Rename '{old}' to '{new}'?": "Vaihdetaanko nimen ”{old}” tilalle ”{new}”?",
    "'{name}' is already a hidden shift, so the two become one.":
        "”{name}” on jo piilotettu vuorotyyppi, joten nämä kaksi yhdistetään.",
    "'{name}' is already in the list, so the two become one.":
        "”{name}” on jo listalla, joten nämä kaksi yhdistetään.",
    "This renames it in {n} past entry.": "Nimi vaihtuu {n} aiemmassa vuorossa.",
    "This renames it in {n} past entries.": "Nimi vaihtuu {n} aiemmassa vuorossa.",
    "Also rename it in {n} past entry?": "Vaihdetaanko nimi myös {n} aiemmassa vuorossa?",
    "Also rename it in {n} past entries?": "Vaihdetaanko nimi myös {n} aiemmassa vuorossa?",
    "Rename everywhere": "Vaihda kaikkialla",
    "Only in the list": "Vain listalla",
    "The shift could not be renamed:": "Vuorotyypin nimeä ei voitu vaihtaa:",
    "The shift that is still open could not be renamed and stays '{name}'.":
        "Kesken olevan vuoron nimeä ei voitu vaihtaa, joten se on yhä ”{name}”.",
    "A shift is either hidden or not.": "Vuorotyyppi on joko piilotettu tai ei.",
    "Keep at least one shift in the list.": "Jätä listalle vähintään yksi vuorotyyppi.",
    "The shift list has changed. Please try again.":
        "Vuorotyyppien lista on muuttunut. Yritä uudelleen.",
    "The backup could not be written:": "Varmuuskopiota ei voitu tallentaa:",
    "Nothing to back up yet: no shifts have been saved.":
        "Ei vielä varmuuskopioitavaa: yhtään vuoroa ei ole tallennettu.",
    "Backed up to backups\\{name}.": "Varmuuskopio tallennettu: backups\\{name}.",
    "That backup no longer exists.": "Varmuuskopiota ei enää ole.",
    "That backup can't be read, so it can't be restored.":
        "Varmuuskopiota ei voi lukea, joten sitä ei voi palauttaa.",
    "Restore backup": "Palauta varmuuskopio",
    "Replace your shifts and settings with the copy from {when} ({n} shift)?":
        "Korvataanko vuorosi ja asetuksesi varmuuskopiolla, joka on tallennettu {when} ({n} "
        "vuoro)?",
    "Replace your shifts and settings with the copy from {when} ({n} shifts)?":
        "Korvataanko vuorosi ja asetuksesi varmuuskopiolla, joka on tallennettu {when} ({n} "
        "vuoroa)?",
    "You have {n} shift now.": "Sinulla on nyt {n} vuoro.",
    "You have {n} shifts now.": "Sinulla on nyt {n} vuoroa.",
    "Your current data is copied to the backups folder first, so you can go back.":
        "Nykyiset tietosi kopioidaan ensin backups-kansioon, joten voit palata niihin.",
    "The backup could not be restored, nothing was changed:":
        "Varmuuskopiota ei voitu palauttaa, mitään ei muutettu:",
    "Restored the backup from {date}.": "Palautettiin varmuuskopio päivältä {date}.",
    "Your previous data is in backups\\{name}.":
        "Aiemmat tietosi ovat tiedostossa backups\\{name}.",
    "That time off no longer exists.": "Poissaoloa ei enää ole.",
    "That is not a saved time off.": "Tämä ei ole tallennettu poissaolo.",
    "{absence} is already on those days.": "Näillä päivillä on jo poissaolo: {absence}.",
    "Enter the first day (e.g. 5.7.2027).": "Anna ensimmäinen päivä (esim. 5.7.2027).",
    "Enter a last day on or after the first (e.g. 16.7.2027).":
        "Viimeinen päivä ei voi olla ennen ensimmäistä (esim. 16.7.2027).",
    "Choose what kind of time off it is.": "Valitse poissaolon tyyppi.",
    "The time off could not be saved:": "Poissaoloa ei voitu tallentaa:",
    "The time off could not be deleted:": "Poissaoloa ei voitu poistaa:",
    "The time off could not be restored:": "Poissaoloa ei voitu palauttaa:",
    "Pick a valid date range.": "Valitse kelvollinen ajanjakso.",
    "Pick a range of at most about ten years, with the end after the start.":
        "Valitse enintään noin kymmenen vuoden ajanjakso, jonka loppu on alun jälkeen.",
    "Group by day, week or month.": "Ryhmittele päivän, viikon tai kuukauden mukaan.",
    "Unknown achievement.": "Tuntematon saavutus.",
    "Achievements could not be saved:": "Saavutuksia ei voitu tallentaa:",
    "Could not write:\n{path}\n\nThe file is probably open in Excel — close it and try again.":
        "Tiedostoa ei voitu tallentaa:\n{path}\n\nSe on luultavasti auki Excelissä — sulje se "
        "ja yritä uudelleen.",
    "Could not export:": "Vienti ei onnistunut:",
    "Timesheet saved to:\n{path}": "Tuntilista tallennettu:\n{path}",
    "Hours saved to:\n{path}": "Tunnit tallennettu:\n{path}",
    "Export as xlsx or csv.": "Vie xlsx- tai csv-muodossa.",
    "The installed Image OCR DLC could not be loaded ({error}). Reinstall or remove it.":
        "Asennettua Image OCR -lisäosaa ei voitu ladata ({error}). Asenna se uudelleen tai "
        "poista se.",
    "The installed Image OCR DLC could not be loaded. Reinstall or remove it.":
        "Asennettua Image OCR -lisäosaa ei voitu ladata. Asenna se uudelleen tai poista se.",
    "The Image OCR DLC in the source folder could not be loaded ({error}).":
        "Lähdekoodikansion Image OCR -lisäosaa ei voitu ladata ({error}).",
    "Could not install the DLC:": "Lisäosaa ei voitu asentaa:",
    "Remove Image OCR": "Poista Image OCR",
    "Remove the Image OCR DLC?\n\nYour saved entries are not affected.":
        "Poistetaanko Image OCR -lisäosa?\n\nTallennetut vuorosi säilyvät.",
    "Could not check for updates:": "Päivityksiä ei voitu tarkistaa:",
    "You're up to date (v{version}).": "Sovellus on ajan tasalla (v{version}).",
    "A newer Image OCR DLC (v{version}) is available — see the DLC Store below.":
        "Image OCR -lisäosasta on uudempi versio (v{version}) — katso DLC-kauppa alempana.",
    "Updates can only be installed from the installed app, not when running from source.":
        "Päivitykset voi asentaa vain asennetussa sovelluksessa, ei lähdekoodista ajettaessa.",
    "No update has been found yet — check for updates first.":
        "Päivitystä ei ole vielä löytynyt — tarkista päivitykset ensin.",
    "Your data couldn't be backed up, so the update was not installed:":
        "Tietojasi ei voitu varmuuskopioida, joten päivitystä ei asennettu:",
    "The update could not be installed:": "Päivitystä ei voitu asentaa:",
}

# storage.py, import_excel.py, excel_export.py, updater.py, services/: errors
# the app shows (not what goes into an exported file)
FILES = {
    "Holiday": "Loma",
    "Sick leave": "Sairausloma",
    "Flex day": "Saldovapaa",
    "Other day off": "Muu vapaa",
    "Your hours file (data.json) is damaged and no backup of it could be read.\n\nThe damaged "
    "file was kept as {file}. Backups are in {folder}.":
        "Tuntitiedostosi (data.json) on vioittunut, eikä yhtään sen varmuuskopiota voitu "
        "lukea.\n\nVioittunut tiedosto on tallessa nimellä {file}. Varmuuskopiot ovat kansiossa "
        "{folder}.",
    "The shift name must be text.": "Vuorotyypin nimen pitää olla tekstiä.",
    "Shift names can't contain line breaks, tabs or other control characters.":
        "Vuorotyypin nimessä ei voi olla rivinvaihtoja, sarkaimia tai muita ohjausmerkkejä.",
    "Shift names can be at most {max} characters.":
        "Vuorotyypin nimessä voi olla enintään {max} merkkiä.",
    "The note must be text.": "Muistiinpanon pitää olla tekstiä.",
    "Notes can't contain control characters.": "Muistiinpanossa ei voi olla ohjausmerkkejä.",
    "Notes can be at most {max} characters.": "Muistiinpanossa voi olla enintään {max} merkkiä.",
    "{row} on {sheet}": "{row} taulukossa {sheet}",
    "Could not read the times on {dates}. That shift is in the file as text and counts as 0 "
    "hours.":
        "Päivän {dates} kellonaikoja ei voitu lukea. Vuoro on tiedostossa tekstinä ja lasketaan "
        "0 tunniksi.",
    "Could not read the times on {dates}. Those shifts are in the file as text and count as 0 "
    "hours.":
        "Päivien {dates} kellonaikoja ei voitu lukea. Vuorot ovat tiedostossa tekstinä ja "
        "lasketaan 0 tunniksi.",
    "Could not read the date {dates}. It is in the file as text.":
        "Päivämäärää {dates} ei voitu lukea. Se on tiedostossa tekstinä.",
    "Could not read the dates {dates}. They are in the file as text.":
        "Päivämääriä {dates} ei voitu lukea. Ne ovat tiedostossa tekstinä.",
    "The shift on {dates} has no end time, so it counts as 0 hours.":
        "Vuorolta puuttuu lopetusaika ({dates}), joten se on tiedostossa 0 tuntia.",
    "The shifts on {dates} have no end time, so they count as 0 hours.":
        "Vuoroilta puuttuu lopetusaika ({dates}), joten ne ovat tiedostossa 0 tuntia.",
    "Download was incomplete ({written} of {expected} bytes) — update aborted.":
        "Lataus jäi kesken ({written}/{expected} tavua) — päivitys keskeytettiin.",
    "Checksum file is malformed.": "Tarkistussummatiedosto on virheellinen.",
    "Update download URL is not trusted — update aborted.":
        "Päivityksen latausosoite ei ole luotettu — päivitys keskeytettiin.",
    "This release has no checksum file, so the installer can't be verified — update aborted. "
    "Download it from the releases page instead.":
        "Julkaisussa ei ole tarkistussummatiedostoa, joten asennusohjelmaa ei voi varmistaa — "
        "päivitys keskeytettiin. Lataa se sen sijaan julkaisusivulta.",
    "Checksum URL is not trusted — update aborted.":
        "Tarkistussumman osoite ei ole luotettu — päivitys keskeytettiin.",
    "Installer checksum mismatch — the download may be corrupted or tampered with. Update "
    "aborted.":
        "Asennusohjelman tarkistussumma ei täsmää — lataus voi olla vioittunut tai peukaloitu. "
        "Päivitys keskeytettiin.",
    "missing {names}": "puuttuu: {names}",
    "The GitHub repository hasn't been set up yet.\nUpdate GITHUB_REPO in version.py first.":
        "GitHub-tietovarastoa ei ole vielä määritetty.\nPäivitä ensin GITHUB_REPO tiedostoon "
        "version.py.",
    "DLC download URL is not trusted — install aborted.":
        "Lisäosan latausosoite ei ole luotettu — asennus keskeytettiin.",
    "The Image OCR DLC is part of the source folder here, so it can't be installed or removed "
    "from the app.":
        "Image OCR -lisäosa on tässä osa lähdekoodikansiota, joten sitä ei voi asentaa tai "
        "poistaa sovelluksesta.",
    "The DLC has no published checksum, so it was not installed.":
        "Lisäosalle ei ole julkaistu tarkistussummaa, joten sitä ei asennettu.",
    "Published DLC checksum is malformed.": "Lisäosan julkaistu tarkistussumma on virheellinen.",
    "DLC checksum mismatch — the download may be corrupted or tampered with. Install aborted.":
        "Lisäosan tarkistussumma ei täsmää — lataus voi olla vioittunut tai peukaloitu. Asennus "
        "keskeytettiin.",
    "Could not write DLC file: {error}": "Lisäosan tiedostoa ei voitu tallentaa: {error}",
    "Could not remove DLC file: {error}": "Lisäosan tiedostoa ei voitu poistaa: {error}",
    "Something went wrong while talking to GitHub. Try again later.":
        "Yhteydessä GitHubiin meni jokin vikaan. Yritä myöhemmin uudelleen.",
    "GitHub's security certificate could not be verified, so the connection was stopped.\n\n"
    "Antivirus HTTPS scanning, a network proxy or a wrong date and time on this PC can cause "
    "this.":
        "GitHubin varmennetta ei voitu vahvistaa, joten yhteys katkaistiin.\n\nSyynä voi olla "
        "virustorjunnan HTTPS-tarkistus, välityspalvelin tai tietokoneen väärä päivä tai "
        "kellonaika.",
    "GitHub took too long to answer. The connection may be slow or busy — try again in a moment.":
        "GitHub ei vastannut ajoissa. Yhteys voi olla hidas tai ruuhkainen — yritä hetken "
        "päästä uudelleen.",
    "GitHub could not be reached. Check that this PC is connected to the internet, then try "
    "again.":
        "GitHubiin ei saatu yhteyttä. Tarkista, että tietokone on yhteydessä internetiin, ja "
        "yritä uudelleen.",
    "GitHub turned the request down (error {code}). Try again later.":
        "GitHub hylkäsi pyynnön (virhe {code}). Yritä myöhemmin uudelleen.",
    "GitHub is limiting requests right now (too many checks). Try again in an hour.":
        "GitHub rajoittaa nyt pyyntöjä (liian monta tarkistusta). Yritä uudelleen tunnin päästä.",
    "GitHub had a problem answering (error {code}). Try again later.":
        "GitHubilla oli ongelma vastaamisessa (virhe {code}). Yritä myöhemmin uudelleen.",
}

# achievements.py, records.py, stats.py, balance.py
STATS = {
    "First shift": "Ensimmäinen vuoro",
    "Save your first shift.": "Tallenna ensimmäinen vuorosi.",
    "10 hours": "10 tuntia",
    "Log 10 hours in total.": "Kerrytä yhteensä 10 tuntia.",
    "On target": "Tavoitteessa",
    "Hit your daily target on 10 days.": "Täytä päivätavoitteesi 10 päivänä.",
    "Through the night": "Läpi yön",
    "Work a shift past midnight.": "Tee vuoro, joka jatkuu yli puolenyön.",
    "Unlucky for some": "Epäonnen päivä",
    "Work a shift on Friday the 13th.": "Tee vuoro perjantaina 13. päivä.",
    "1337": "1337",
    "Start a shift at exactly 13:37.": "Aloita vuoro tasan klo 13:37.",
    "Double header": "Tuplavuoro",
    "Work two shifts on the same day.": "Tee kaksi vuoroa samana päivänä.",
    "100 hours": "100 tuntia",
    "Log 100 hours in total.": "Kerrytä yhteensä 100 tuntia.",
    "Full week": "Täysi viikko",
    "Hit your target on 5 workdays in a row (weekends, public holidays and time off don't count).":
        "Täytä tavoitteesi 5 työpäivänä peräkkäin (viikonloppuja, pyhäpäiviä ja poissaoloja ei lasketa).",
    "Regular": "Vakiokasvo",
    "Work at least one shift in 4 weeks in a row.":
        "Tee vähintään yksi vuoro 4 viikkona peräkkäin.",
    "Early bird": "Aamuvirkku",
    "Start a shift before 06:00.": "Aloita vuoro ennen klo 06:00.",
    "Night owl": "Yökyöpeli",
    "Keep working past 22:00.": "Ole töissä vielä klo 22:00 jälkeen.",
    "€1 000 earned": "1 000\u00a0€ ansaittu",
    "Earn €1 000 in total.": "Ansaitse yhteensä 1 000\u00a0€.",
    "250 hours": "250 tuntia",
    "Log 250 hours in total.": "Kerrytä yhteensä 250 tuntia.",
    "Joulutonttu": "Joulutonttu",
    "Work a shift between Christmas Eve and Boxing Day.":
        "Tee vuoro jouluaaton ja tapaninpäivän välillä.",
    "500 hours": "500 tuntia",
    "Log 500 hours in total.": "Kerrytä yhteensä 500 tuntia.",
    "Bullseye": "Napakymppi",
    "Hit your daily target on 50 days.": "Täytä päivätavoitteesi 50 päivänä.",
    "Marathon": "Maraton",
    "Work a single 12-hour shift.": "Tee yksi 12 tunnin vuoro.",
    "€10 000 earned": "10 000\u00a0€ ansaittu",
    "Earn €10 000 in total.": "Ansaitse yhteensä 10 000\u00a0€.",
    "Centurion": "Sadanpäämies",
    "Save 100 shifts.": "Tallenna 100 vuoroa.",
    "Fortnight": "Kaksi viikkoa putkeen",
    "Hit your target on 10 workdays in a row (weekends, public holidays and time off don't count).":
        "Täytä tavoitteesi 10 työpäivänä peräkkäin (viikonloppuja, pyhäpäiviä ja poissaoloja ei lasketa).",
    "Seasoned": "Konkari",
    "Work at least one shift in 12 weeks in a row.":
        "Tee vähintään yksi vuoro 12 viikkona peräkkäin.",
    "No days off": "Ei vapaapäiviä",
    "Work every day of one week, Monday to Sunday.":
        "Tee töitä viikon jokaisena päivänä maanantaista sunnuntaihin.",
    "One year in": "Vuosi takana",
    "Work a shift a year after your first one.": "Tee vuoro vuoden päästä ensimmäisestä.",
    "1000 hours": "1000 tuntia",
    "Log 1000 hours in total.": "Kerrytä yhteensä 1000 tuntia.",
    "2500 hours": "2500 tuntia",
    "Log 2500 hours in total.": "Kerrytä yhteensä 2500 tuntia.",
    "Inferno": "Inferno",
    "Work a single shift long enough to reach the ☄️ inferno fire (125% of your target).":
        "Tee niin pitkä vuoro, että liekki yltyy ☄️ infernoksi (125\u00a0% tavoitteestasi).",
    "Blue flame": "Sininen liekki",
    "Clock out in blue overtime fire (past your daily target).":
        "Lopeta vuoro sinisen ylityöliekin palaessa (yli päivätavoitteen).",
}

# holidays.py: nothing to translate, the names are Finnish in both languages
HOLIDAYS = {
}

PARTS = (SHARED, SHELL, CONTROLLER, FILES, STATS, HOLIDAYS)
TEXTS = {key: text for part in PARTS for key, text in part.items()}
