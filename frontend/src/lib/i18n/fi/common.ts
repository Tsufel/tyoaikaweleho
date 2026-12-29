// Finnish: what every view shares. A text used in one area only belongs in
// that area's file. The same key may be in two files, with the same Finnish.

export const common: Record<string, string> = {
  // buttons
  'Add': 'Lisää',
  'Back': 'Takaisin',
  'Cancel': 'Peruuta',
  'Clear': 'Tyhjennä',
  'Close': 'Sulje',
  'Delete': 'Poista',
  'Discard': 'Hylkää',
  'Dismiss': 'Sulje',
  'Edit': 'Muokkaa',
  'Hide': 'Piilota',
  'Import': 'Tuo',
  'Later': 'Myöhemmin',
  'No': 'Ei',
  'OK': 'OK',
  'Remove': 'Poista',
  'Rename': 'Nimeä uudelleen',
  'Retry': 'Yritä uudelleen',
  'Save': 'Tallenna',
  'Show in folder': 'Näytä kansiossa',
  'Try again': 'Yritä uudelleen',
  'Undo': 'Kumoa',
  'View': 'Näytä',
  'Yes': 'Kyllä',

  // the app's parts
  'Achievements': 'Saavutukset',
  'Keyboard shortcuts': 'Pikanäppäimet',
  'Settings': 'Asetukset',
  'Shifts': 'Vuorot',
  'Stats': 'Tilastot',
  'Timer': 'Ajastin',

  // time and pay
  'Date': 'Päivä',
  'Day': 'Päivä',
  'Earnings': 'Ansiot',
  'Hours': 'Tunnit',
  'Job / Shift': 'Työ / vuoro',
  'Month': 'Kuukausi',
  'Note (optional)': 'Muistiinpano (valinnainen)',
  'Start time': 'Aloitusaika',
  'Supplements': 'Palkanlisät',
  'Time In': 'Aloitus',
  'Time Out': 'Lopetus',
  'Time balance': 'Saldo',
  'Time off': 'Poissaolo',
  'Total': 'Yhteensä',
  'Week': 'Viikko',
  'Year': 'Vuosi',

  // picking a date or a time
  'Choose date': 'Valitse päivä',
  'Choose time': 'Valitse aika',
  'Next month': 'Seuraava kuukausi',
  'Next year': 'Seuraava vuosi',
  'Previous month': 'Edellinen kuukausi',
  'Previous year': 'Edellinen vuosi',

  // states
  'Loading': 'Ladataan',
  'None': 'Ei mitään',
  'Off': 'Pois',
  'Something went wrong': 'Jokin meni vikaan',
  'Unsaved changes': 'Tallentamattomia muutoksia',

  // counts
  '1 day': '1 päivä',
  '{n} days': '{n} päivää',
  '1 shift': '1 vuoro',
  '{n} shifts': '{n} vuoroa',

  // lib/time.ts: under the time fields
  'Duration: —': 'Kesto: —',
  'No time out yet — the shift counts as 0h': 'Ei lopetusaikaa vielä — vuoro lasketaan 0 tuntina',
  'Duration: {time}': 'Kesto: {time}',
  '+1 day': '+1 päivä',
  '{time} paid': 'palkallista {time}',
  'unusually long': 'epätavallisen pitkä',
};
