<script lang="ts">
  import { onDestroy } from 'svelte';
  import { get } from 'svelte/store';
  import wizard from '../../assets/wizard.webp';
  import { emitFx } from '../../fx/fire/fxBus';
  import { api } from '../../lib/api';
  import type { Appearance, ExportFormat, Language, PetKind, RoundMode, RoundStep } from '../../lib/api/types';
  import { BREAK_MAX, breakExample, minutesText } from '../../lib/breaks';
  import { rangeText } from '../../lib/absences';
  import { balanceProblem, type BalanceField } from '../../lib/balance';
  import { sameShift } from '../../lib/jobShifts';
  import { finnish, t, tn } from '../../lib/i18n';
  import Rich from '../../lib/i18n/Rich.svelte';
  import { switchLanguage } from '../../lib/i18n/switchLanguage';
  import { fly, stagger } from '../../lib/motion';
  import { roundingExample } from '../../lib/rounding';
  import { registerCommand, runCommand } from '../../lib/shortcuts';
  import { bootstrap, navigate } from '../../lib/stores/app';
  import { alert, askYesNoCancel, choose, reportError } from '../../lib/stores/confirm';
  import { registerCloseGuard } from '../../lib/stores/editGuard';
  import { refreshMonth } from '../../lib/stores/entries';
  import { liquidGlass } from '../../lib/glass/liquidGlass';
  import { glassBlock } from '../../lib/stores/glass';
  import { prefersReducedMotion } from '../../lib/stores/motion';
  import { applySettings, dlc, refreshAutostart, saveUiPrefs, setAutostart, settings, shifts } from '../../lib/stores/settings';
  import { refreshTimer } from '../../lib/stores/timer';
  import { toast } from '../../lib/stores/toasts';
  import { hhmm, noBreak, parseDateInput, parsePayRate, WEEKDAYS, WEEKDAYS_SHORT } from '../../lib/time';
  import { appearancePreview } from '../../lib/theme/theme';
  import Button from '../../lib/ui/Button.svelte';
  import CalendarPopover from '../../lib/ui/CalendarPopover.svelte';
  import Combobox from '../../lib/ui/Combobox.svelte';
  import Field, { describedBy } from '../../lib/ui/Field.svelte';
  import GlassCard from '../../lib/ui/GlassCard.svelte';
  import Icon, { type IconName } from '../../lib/ui/Icon.svelte';
  import Kbd from '../../lib/ui/Kbd.svelte';
  import Segmented from '../../lib/ui/Segmented.svelte';
  import Switch from '../../lib/ui/Switch.svelte';
  import TextInput from '../../lib/ui/TextInput.svelte';
  import TimeInput from '../../lib/ui/TimeInput.svelte';
  import {
    balanceFault,
    balanceOf,
    balanceRead,
    breakRuleOf,
    checkOutcome,
    clampTarget,
    dlcView,
    fieldOf,
    formatTarget,
    formFromSettings,
    hoursError,
    isDirty,
    draftFromForm,
    payPreview,
    payRateWarning,
    reminderFault,
    SHORTCUTS,
    TARGET_MAX,
    TARGET_MIN,
    TARGET_STEP,
    toggleDay,
    typedError,
    type CheckState,
    type FormField,
  } from './settingsLogic';
  import { dlcBusy, installDlc, openDownloadPage, promptUpdate, removeDlc } from './updateFlow';
  import DataCard from './DataCard.svelte';
  import PayRates from './PayRates.svelte';
  import { loadShifts } from './shiftFlow';
  import ShiftManager from './ShiftManager.svelte';
  import Supplements from './Supplements.svelte';
  import { DEFAULT_PET_NAME, PET_NAME_MAX } from '../pet/petLogic';
  import { commitPetName } from '../pet/petState';

  // raw: the form must not share its lists with it
  let initial = $state.raw(formFromSettings(get(settings)));
  // svelte-ignore state_referenced_locally
  let form = $state({ ...initial });
  let errors = $state<Partial<Record<FormField, string>>>({});
  let saving = $state(false);
  let leaving = false;
  let switching = false;
  let languageReset = $state(0);
  let check = $state<CheckState>({ kind: 'idle' });
  let newShift = $state('');
  let addingShift = $state(false);

  const els: Partial<Record<FormField, HTMLElement | undefined>> = $state({});

  let payRates = $state<PayRates>();
  let supplements = $state<Supplements>();
  let shiftManager = $state<ShiftManager>();
  const dirty = $derived(
    isDirty(initial, form) || !!payRates?.pending() || !!supplements?.pending() || !!shiftManager?.pending() || !!newShift.trim(),
  );
  const version = $derived($bootstrap?.version ?? '');
  const rate = $derived(parsePayRate(form.pay_rate));
  const payHint = $derived(payPreview(rate, form.target_hours));
  const payWarning = $derived(errors.pay_rate ? null : payRateWarning(rate));
  const dv = $derived(dlcView($dlc));
  const roundExample = $derived(
    roundingExample({ enabled: true, mode: form.round_mode, step: Number(form.round_step) as RoundStep }),
  );

  const breakLine = $derived(breakExample(breakRuleOf(form)));

  /** Which reminder field the error is about; it's shown under that one. */
  const remindFault = $derived(errors.reminders ? reminderFault(form) : null);

  /** The same for the time balance. */
  const balFault = $derived(errors.balance ? balanceFault(form) : null);
  const balLine = $derived.by(() => {
    const r = balanceOf(form);
    return balanceProblem(r) ? hoursError(form.balance_hours) : t('{time} a week.', { time: minutesText(r.day_minutes * r.days.length) });
  });
  let balCalBtn = $state<HTMLButtonElement>();
  let balCal = $state(false);
  const balNote = (f: BalanceField) => (balFault === f ? 'set-balance-error' : undefined);

  const appearanceOptions: { value: Appearance; label: string; icon: IconName }[] = [
    { value: 'System', label: t('System'), icon: 'monitor' },
    { value: 'Light', label: t('Light'), icon: 'sun' },
    { value: 'Dark', label: t('Dark'), icon: 'moon' },
  ];
  // each in its own language, so it can be found from the wrong one
  const languageOptions: { value: Language; label: string }[] = [
    { value: 'en', label: 'English' },
    { value: 'fi', label: 'Suomi' },
  ];
  const exportOptions: { value: ExportFormat; label: string; hint: string }[] = [
    { value: 'Simple', label: t('Simple'), hint: t('Clean sheet: date, times and hours.') },
    { value: 'Full', label: t('Full'), hint: t('The original detailed EAS timesheet layout.') },
  ];

  const roundModeOptions: { value: RoundMode; label: string }[] = [
    { value: 'nearest', label: t('Nearest') },
    { value: 'up', label: t('Up') },
    { value: 'down', label: t('Down') },
  ];
  const roundStepOptions: { value: `${RoundStep}`; label: string }[] = [
    { value: '15', label: '15 min' },
    { value: '30', label: '30 min' },
    { value: '60', label: '1 h' },
  ];

  function setAppearance(a: Appearance) {
    form.appearance = a;
    appearancePreview.set(a === get(settings).appearance ? null : a);
  }

  function clearError(f: FormField) {
    if (errors[f]) errors = { ...errors, [f]: undefined };
  }

  function showError(f: FormField, message: string) {
    // focus first: a time field that loses it reports a change, which would
    // clear the error again
    if (f === 'reminders') {
      // three fields share this error: go to the one that's wrong
      document.getElementById(`set-remind-${reminderFault(form)}`)?.focus();
    } else if (f === 'balance') {
      document.getElementById(`set-balance-${balanceFault(form)}`)?.focus();
    } else if (f === 'break_rule' && hoursError(form.break_shift)) {
      document.getElementById('set-break-shift')?.focus();
    } else {
      (els[f]?.querySelector?.('input') ?? els[f])?.focus?.();
    }
    errors = { [f]: message };
  }

  const save = () => saveForm(true);

  /** The save that runs now, or the last one. */
  let saveRun = Promise.resolve(false);

  function saveForm(leave: boolean): Promise<boolean> {
    if (saving) return Promise.resolve(false);
    return (saveRun = runSave(leave));
  }

  async function runSave(leave: boolean): Promise<boolean> {
    saving = true;
    try {
      const unclear = typedError(form);
      if (unclear) {
        showError(unclear.field, unclear.message);
        return false;
      }
      if (payRates && !payRates.commitAdd()) return false;
      if (supplements && !supplements.commitAdd()) return false;
      // these save on their own, so they go first: their failure keeps the form
      if (shiftManager?.pending() && !(await shiftManager.commitRename())) return false;
      if (newShift.trim() && !(await addShift(true))) return false;
      const r = await api.save_settings(draftFromForm(form, get(settings)));
      if (r.status === 'invalid') {
        const f = fieldOf(r.field);
        if (f) {
          showError(f, r.message);
        } else {
          await reportError(r, t('Could not save settings'));
        }
        return false;
      }
      if (!r.ok) {
        await reportError(r, t('Could not save settings'));
        return false;
      }
      errors = {};
      applySettings(r.settings, r.shifts);
      appearancePreview.set(null);
      void refreshTimer();
      void refreshMonth();
      if (!leave) {
        initial = formFromSettings(get(settings));
        form = { ...initial };
        return true;
      }
      leaving = true;
      await navigate('main');
      toast(r.message ?? t('Settings saved.'), { tone: 'success', ms: 2500 });
      return true;
    } finally {
      saving = false;
    }
  }

  async function back(): Promise<void> {
    if (saving || leaving) return;
    if (dirty) {
      const yes = await askYesNoCancel(t('Save changes?'), t('You changed some settings.\n\nSave them before going back?'));
      if (yes === null) return;
      if (yes) {
        await save();
        return;
      }
    }
    appearancePreview.set(null);
    leaving = true;
    await navigate('main');
  }

  /** Closing Weleho loses what's unsaved, so ask first. False keeps it open. */
  async function settleClose(): Promise<boolean> {
    if (saving && !(await saveRun)) return false;
    if (leaving) return true;
    await savePetName();
    if (!dirty) return true;
    await api.open_window(); // Quit in the tray menu: the window may be hidden
    const id = await choose({
      title: t('Save changes?'),
      message: t('You changed some settings.\n\nSave them before closing Weleho?'),
      icon: 'question',
      options: [
        { id: 'save', label: t('Save'), variant: 'primary' },
        { id: 'discard', label: t('Discard'), variant: 'neutral' },
        { id: 'cancel', label: t('Cancel'), variant: 'neutral' },
      ],
      default: 'save',
      cancel: 'cancel',
    });
    return id === 'save' ? saveForm(false) : id === 'discard';
  }

  async function checkNow() {
    if (check.kind === 'checking') return;
    check = { kind: 'checking' };
    const r = await api.check_updates();
    if (!r.ok) {
      check = {
        kind: 'error',
        message: r.status === 'error' ? r.error.message : (r.message ?? t('Could not check for updates.')),
      };
      return;
    }
    check = checkOutcome(r.app, r.dlc, version);
    if (r.dlc?.available && r.dlc.latest && $dlc.state !== 'missing') {
      dlc.update((d) => ({ ...d, update_version: r.dlc!.latest }));
    }
    if (check.kind === 'available') void promptUpdate(check.version, check.current, { wait: false });
  }

  let adding: Promise<boolean> | null = null;
  /** False when there is a name that wasn't added. `bySave` is Save adding
   *  it: the default then stays the one the form shows. */
  const addShift = (bySave = false) => (adding ??= runAdd(bySave).finally(() => (adding = null)));

  async function runAdd(bySave: boolean): Promise<boolean> {
    const name = newShift.trim();
    if (!name) return true;
    addingShift = true;
    try {
      const r = await api.add_job_shift(name);
      if (!r.ok) {
        await reportError(r, t('Could not add the shift'));
        return false;
      }
      shifts.set(r.shifts);
      void loadShifts();
      if (!r.added && !bySave) {
        await alert(t('Already exists'), r.message ?? t("'{name}' is already in the shift list.", { name }), 'info');
        return false;
      }
      newShift = '';
      if (bySave) return true;
      form.default_job_shift = r.shifts.find((s) => s.toLowerCase() === name.toLowerCase()) ?? name;
      clearError('default_job_shift');
      toast(t("Added '{name}' to your shifts.", { name }), { tone: 'success', ms: 2500 });
      return true;
    } finally {
      addingShift = false;
    }
  }

  /** The list saves at once and the default follows a rename or a hide, so
   *  bring that field up to date without touching the rest of the form. */
  function shiftChanged(name: string, now: string | null) {
    const saved = get(settings).default_job_shift;
    if (form.default_job_shift === initial.default_job_shift) form.default_job_shift = saved;
    else if (sameShift(form.default_job_shift, name)) form.default_job_shift = now ?? saved;
    initial = { ...initial, default_job_shift: saved };
  }

  async function openShiftsFile() {
    const r = await api.open_shifts_file();
    if (!r.ok) await reportError(r, t('Could not open shifts.txt'));
  }

  async function toggleLulz(v: boolean) {
    await saveUiPrefs({ lulz: v });
  }
  async function toggleLulzSound(v: boolean) {
    // emitted after the save resolves; relies on the click's (sticky) user activation to unlock audio
    if ((await saveUiPrefs({ lulz_sound: v })) && v) emitFx({ kind: 'soundcheck' });
  }
  async function toggleReduce(v: boolean) {
    await saveUiPrefs({ reduce_effects: v });
  }
  /** The page opens again in the new language, so first settle what's unsaved. */
  async function setLanguage(to: Language) {
    if (switching || saving) {
      languageReset++;
      return;
    }
    switching = true;
    try {
      if (dirty) {
        const yes = await askYesNoCancel(
          t('Save changes?'),
          t('You changed some settings.\n\nSave them before changing the language?'),
        );
        if (yes === null || (yes && !(await saveForm(false)))) return;
      }
      await savePetName();
      if (await saveUiPrefs({ language: to })) switchLanguage(to, { settings: true });
    } finally {
      switching = false;
      languageReset++; // Segmented already shows the one that was picked
    }
  }
  async function toggleGlass(v: boolean) {
    await saveUiPrefs({ liquid_glass: v });
  }
  async function toggleTrayIcon(v: boolean) {
    await saveUiPrefs({ tray_icon: v });
  }
  async function toggleCloseToTray(v: boolean) {
    await saveUiPrefs({ close_to_tray: v });
  }
  async function toggleAutostart(v: boolean) {
    await setAutostart(v);
  }
  const petOptions: { value: PetKind; label: string }[] = [
    { value: 'off', label: t('Off') },
    { value: 'familiar', label: t('Familiar') },
    { value: 'wizard', label: t('Wizard') },
  ];
  async function setPet(v: PetKind) {
    await saveUiPrefs({ pet: v, pet_hint_seen: true });
  }
  /** The shortcut list is folded away until asked for. */
  let keysOpen = $state(false);
  let petNameDraft = $state(get(settings).ui_prefs.pet_name);
  let petNameInput = $state<HTMLInputElement>();
  // follow a rename made in the pet sheet, unless the user is typing here
  $effect(() => {
    const saved = $settings.ui_prefs.pet_name;
    if (document.activeElement !== petNameInput) petNameDraft = saved;
  });
  async function savePetName() {
    const sent = petNameDraft;
    const saved = await commitPetName(sent);
    // keep anything typed while the save was in flight
    if (petNameDraft === sent) petNameDraft = saved;
  }

  const offs = [
    registerCommand('settings.save', () => void save()),
    registerCommand('settings.back', () => back()),
    registerCloseGuard(settleClose),
  ];
  // Task Manager may have changed Start with Windows since it was last read
  const reread = () => void refreshAutostart();
  reread();
  window.addEventListener('focus', reread);
  onDestroy(() => {
    offs.forEach((f) => f());
    window.removeEventListener('focus', reread);
    appearancePreview.set(null);
  });

  const lulz = $derived($settings.ui_prefs.lulz);
  const reduceFx = $derived($settings.ui_prefs.reduce_effects);
  const lulzBlocked = $derived(reduceFx || $prefersReducedMotion);
  const lulzSound = $derived($settings.ui_prefs.lulz_sound);
  const petKind = $derived($settings.ui_prefs.pet);
  const soundOff = $derived(!lulz || lulzBlocked);
  const glassOn = $derived($settings.ui_prefs.liquid_glass);
  const trayIcon = $derived($settings.ui_prefs.tray_icon);
  const autostart = $derived($settings.autostart);
  const checkedAt = (at: number) => {
    const d = new Date(at);
    return finnish ? hhmm(d) : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  };
</script>

<section class="settings" aria-labelledby="settings-title">
  <header class="top glass glass-strong lg-float" in:fly={{ y: -8 }} use:liquidGlass={'settingsTop'}>
    <Button variant="ghost" icon="chevron-left" onclick={back} tooltip={{ text: t('Back'), kbd: 'Esc' }}>{t('Back')}</Button>
    <h2 id="settings-title">
      <span class="title-icon"><Icon name="settings" size={18} /></span>
      {t('Settings')}
      {#if dirty}<span class="unsaved" in:fly={{ x: -6 }}>{t('Unsaved changes')}</span>{/if}
    </h2>
    <Button variant="primary" glow icon="check" loading={saving} onclick={save} tooltip={{ text: t('Save'), kbd: 'Ctrl+S' }}>
      {t('Save')}
    </Button>
  </header>

  <div class="grid">
    <!-- About & updates -->
    <GlassCard tag="section" class="card" aria-labelledby="s-about" padding="20px" radius="lg">
      <div class="card-in" in:fly={{ y: 12, delay: stagger(0, 50) }}>
        <h3 id="s-about"><Icon name="sparkles" size={16} /> {t('About & Updates')}</h3>
        <div class="about">
          <div class="brand">
            <span class="wizard" aria-hidden="true"><img src={wizard} alt="" width="512" height="512" /></span>
            <div>
              <div class="app-name">Työaikaweleho</div>
              <div class="muted mono small">v{version}</div>
            </div>
          </div>
          <Button
            variant="secondary"
            icon="refresh"
            loading={check.kind === 'checking'}
            onclick={checkNow}
          >
            {t(check.kind === 'checking' ? 'Checking…' : 'Check for updates')}
          </Button>
        </div>
        <div class="check-line" aria-live="polite">
          {#if check.kind === 'uptodate'}
            <p class="state ok" in:fly={{ y: 4 }}>
              <Icon name="success" size={15} /> {t("You're up to date (v{version}).", { version: check.version })}
              <span class="muted small">{t('Checked {time}', { time: checkedAt(check.at) })}</span>
            </p>
            {#if check.dlcNote}<p class="state info small">{check.dlcNote}</p>{/if}
          {:else if check.kind === 'available'}
            <p class="state accent" in:fly={{ y: 4 }}>
              <Icon name="download" size={15} /> {t('Version {version} is available.', { version: check.version })}
              <button type="button" class="link" onclick={() => promptUpdate(check.kind === 'available' ? check.version : '', undefined, { wait: false })}>
                {t('Install…')}
              </button>
            </p>
          {:else if check.kind === 'error'}
            <p class="state bad" in:fly={{ y: 4 }}><Icon name="error" size={15} /> {check.message}</p>
            <p class="state small">
              <button type="button" class="link" onclick={() => void openDownloadPage()}>{t('Open download page')}</button>
              <span class="muted">{t('to install the latest version by hand.')}</span>
            </p>
          {/if}
        </div>
      </div>
    </GlassCard>

    <!-- Appearance -->
    <GlassCard tag="section" class="card" aria-labelledby="s-look" padding="20px" radius="lg">
      <div class="card-in" in:fly={{ y: 12, delay: stagger(1, 50) }}>
        <h3 id="s-look"><Icon name="sun" size={16} /> {t('Appearance')}</h3>
        <p class="muted small">{t('Previewed live. Saved when you press Save.')}</p>
        <Segmented label={t('Appearance')} size="sm" value={form.appearance} options={appearanceOptions} onchange={setAppearance} />
        <div class="switch-row look-row">
          <div>
            <div class="row-title">{t('Language')}</div>
            <div class="muted small">{t('Weleho opens again in it. A running timer keeps going. Saved instantly.')}</div>
          </div>
          {#key languageReset}
            <Segmented label={t('Language')} size="sm" value={$settings.ui_prefs.language} options={languageOptions} onchange={setLanguage} />
          {/key}
        </div>
        <div class="switch-row look-row">
          <div>
            <div class="row-title">{t('Liquid glass')}</div>
            <div class="muted small">
              {#if $glassBlock === 'transparency'}
                {t('Off while Windows transparency effects are off.')}
              {:else if $glassBlock === 'contrast'}
                {t('Off while high contrast is on.')}
              {:else if glassOn && reduceFx}
                {t('Refraction is paused while Reduce effects is on.')}
              {:else}
                {t('Clear, refractive glass like on iPhone. Saved instantly.')}
              {/if}
            </div>
          </div>
          <Switch label={t('Liquid glass')} checked={glassOn && !$glassBlock} disabled={!!$glassBlock} onchange={toggleGlass} />
        </div>

        <div class="divider"></div>
        <h3 id="s-fx"><Icon name="flame" size={16} /> {t('Effects')}</h3>
        <div class="switch-row">
          <div>
            <div class="row-title">Lulz <span aria-hidden="true">🔥</span></div>
            <div class="muted small">
              {#if lulzBlocked}
                {t(reduceFx ? 'Off while Reduce effects is on.' : 'Off while system reduced motion is on.')}
              {:else}
                {t('Extra playful effects. Saved instantly.')}
              {/if}
            </div>
          </div>
          <Switch label="Lulz" checked={lulz && !lulzBlocked} disabled={lulzBlocked} onchange={toggleLulz} />
        </div>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Lulz sound')} <span aria-hidden="true">🔊</span></div>
            <div class="muted small">
              {#if soundOff}
                {t('Needs Lulz on.')}
              {:else}
                {t('Synthesized crackle, whoosh and boom. Saved instantly.')}
              {/if}
            </div>
          </div>
          <Switch label={t('Lulz sound')} checked={lulzSound && !soundOff} disabled={soundOff} onchange={toggleLulzSound} />
        </div>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Reduce effects')}</div>
            <div class="muted small">{t('Fewer animations and lighter visuals. Saved instantly.')}</div>
          </div>
          <Switch label={t('Reduce effects')} checked={reduceFx} onchange={toggleReduce} />
        </div>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Pet')} <span aria-hidden="true">🐾</span></div>
            <div class="muted small">{t('A companion on the Timer that grows with your hours. Saved instantly.')}</div>
          </div>
          <Segmented label={t('Pet')} size="sm" value={petKind} options={petOptions} onchange={setPet} />
        </div>
        {#if petKind !== 'off'}
          <Field
            label={t('Pet name')}
            forId="set-petname"
            hint={t('Up to {n} characters. Leave empty for {name}.', { n: PET_NAME_MAX, name: DEFAULT_PET_NAME[petKind] })}
            class="pet-name"
          >
            <TextInput
              id="set-petname"
              bind:value={petNameDraft}
              bind:el={petNameInput}
              maxlength={PET_NAME_MAX}
              placeholder={DEFAULT_PET_NAME[petKind]}
              autocomplete="off"
              spellcheck="false"
              aria-describedby={describedBy('set-petname')}
              onblur={savePetName}
              onkeydown={(e: KeyboardEvent) => e.key === 'Enter' && (e.preventDefault(), void savePetName())}
            />
          </Field>
        {/if}
      </div>
    </GlassCard>

    <!-- Timer & pay -->
    <GlassCard tag="section" class="card" aria-labelledby="s-timer" padding="20px" radius="lg">
      <div class="card-in" in:fly={{ y: 12, delay: stagger(2, 50) }}>
        <h3 id="s-timer"><Icon name="clock" size={16} /> {t('Timer & Pay')}</h3>

        <div bind:this={els.target_hours}>
          <Field label={t('Daily target')} forId="set-target" error={errors.target_hours} hint={t('Fills the ring on the timer page.')}>
            <div class="slider-row">
              <input
                id="set-target"
                type="range"
                min={TARGET_MIN}
                max={TARGET_MAX}
                step={TARGET_STEP}
                bind:value={form.target_hours}
                oninput={() => {
                  form.target_hours = clampTarget(Number(form.target_hours));
                  clearError('target_hours');
                }}
                aria-describedby={describedBy('set-target')}
                aria-valuetext={formatTarget(form.target_hours)}
                style="--p: {((form.target_hours - TARGET_MIN) / (TARGET_MAX - TARGET_MIN)) * 100}%"
              />
              <span class="target-val num">{formatTarget(form.target_hours)}</span>
            </div>
          </Field>
        </div>

        <div class="two">
          <div bind:this={els.default_start_time}>
            <Field label={t('Default start time')} forId="set-start" error={errors.default_start_time} hint={t('Preset for Start at…')}>
              <TimeInput
                id="set-start"
                bind:value={form.default_start_time}
                invalid={!!errors.default_start_time}
                describedby={describedBy('set-start')}
                onchange={() => clearError('default_start_time')}
              />
            </Field>
          </div>
          <div bind:this={els.pay_rate}>
            <Field label={t('Pay rate (€/hr)')} forId="set-rate" error={errors.pay_rate} hint={payHint ?? t('e.g. 20 or 20,50')}>
              <TextInput
                id="set-rate"
                bind:value={form.pay_rate}
                inputmode="decimal"
                mono
                invalid={!!errors.pay_rate}
                aria-describedby={describedBy('set-rate')}
                oninput={() => (clearError('pay_rate'), clearError('pay_rates'))}
              >
                {#snippet leading()}<span class="euro" aria-hidden="true">€</span>{/snippet}
              </TextInput>
            </Field>
            {#if payWarning}
              <p class="pay-warning" role="status">
                <Icon name="warning" size={13} />
                {payWarning}
              </p>
            {/if}
          </div>
        </div>
        <div bind:this={els.pay_rates}>
          <PayRates bind:this={payRates} bind:form error={errors.pay_rates} onedit={() => clearError('pay_rates')} />
        </div>

        <div class="divider"></div>
        <div bind:this={els.supplements}>
          <Supplements bind:this={supplements} bind:form error={errors.supplements} onedit={() => clearError('supplements')} />
        </div>

        <div class="divider"></div>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Round shift times')}</div>
            <div class="muted small">{t('When the timer saves a shift. Shifts you add or edit by hand keep their times.')}</div>
          </div>
          <Switch label={t('Round shift times')} bind:checked={form.round_enabled} onchange={() => clearError('rounding')} />
        </div>
        <!-- an error keeps the choices on screen so it can be fixed -->
        {#if form.round_enabled || errors.rounding}
          <div class="round-row" bind:this={els.rounding}>
            <Segmented label={t('Round')} size="sm" bind:value={form.round_mode} options={roundModeOptions} onchange={() => clearError('rounding')} />
            <Segmented label={t('Round to')} size="sm" bind:value={form.round_step} options={roundStepOptions} onchange={() => clearError('rounding')} />
          </div>
          {#if errors.rounding}
            <p class="pay-warning" role="alert"><Icon name="warning" size={13} /> {errors.rounding}</p>
          {:else}
            <p class="muted small round-example">
              <Rich text={t('{example}. The saved toast offers {keep}.')}>
                {#snippet example()}<span class="num">{roundExample}</span>{/snippet}
                {#snippet keep()}<b>{t('Keep exact')}</b>{/snippet}
              </Rich>
            </p>
          {/if}
        {/if}

        <div class="divider"></div>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Automatic break')}</div>
            <div class="muted small">{t("Takes an unpaid break off long shifts as they're saved. Shifts already saved don't change.")}</div>
          </div>
          <Switch label={t('Automatic break')} bind:checked={form.break_enabled} onchange={() => clearError('break_rule')} />
        </div>
        {#if form.break_enabled || errors.break_rule}
          <div class="break-row" bind:this={els.break_rule}>
            <label for="set-break-deduct">{t('Take off')}</label>
            <div class="break-field">
              <TextInput
                id="set-break-deduct"
                bind:value={form.break_deduct}
                size="sm"
                mono
                inputmode="numeric"
                maxlength={String(BREAK_MAX).length}
                invalid={!!errors.break_rule}
                aria-describedby="set-break-note"
                oninput={() => clearError('break_rule')}
              >
                {#snippet trailing()}<span class="unit" aria-hidden="true">min</span>{/snippet}
              </TextInput>
            </div>
            <label for="set-break-shift">{t('when a shift is at least')}</label>
            <div class="break-field">
              <TextInput
                id="set-break-shift"
                bind:value={form.break_shift}
                size="sm"
                mono
                inputmode="decimal"
                invalid={!!errors.break_rule}
                aria-describedby="set-break-note"
                oninput={() => clearError('break_rule')}
              >
                {#snippet trailing()}<span class="unit" aria-hidden="true">h</span>{/snippet}
              </TextInput>
            </div>
          </div>
          {#if errors.break_rule}
            <p id="set-break-note" class="pay-warning" role="alert"><Icon name="warning" size={13} /> {errors.break_rule}</p>
          {:else}
            <p id="set-break-note" class="muted small round-example">{noBreak(breakLine) || hoursError(form.break_shift) || t('The break is 1 to {n} minutes, and shorter than the shift.', { n: BREAK_MAX })}</p>
          {/if}
        {/if}

        <div class="divider"></div>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Time balance')}</div>
            <div class="muted small">
              {t(
                'Adds up the hours you work over or under your workdays, shown on Stats. Public holidays and time off need no hours; a flex day uses the balance.',
              )}
            </div>
          </div>
          <Switch label={t('Time balance')} bind:checked={form.balance_enabled} onchange={() => clearError('balance')} />
        </div>
        {#if form.balance_enabled || errors.balance}
          <div class="break-row">
            <label for="set-balance-day_minutes">{t('Hours per day##balance')}</label>
            <div class="break-field">
              <TextInput
                id="set-balance-day_minutes"
                bind:value={form.balance_hours}
                size="sm"
                mono
                placeholder="7:30"
                invalid={balFault === 'day_minutes'}
                aria-describedby={balNote('day_minutes') ?? 'set-balance-week'}
                oninput={() => clearError('balance')}
              >
                {#snippet trailing()}<span class="unit" aria-hidden="true">h</span>{/snippet}
              </TextInput>
            </div>
            <span id="set-balance-week" class="muted">{balLine}</span>
          </div>
          {#if balFault === 'day_minutes'}{@render balanceError()}{/if}
          <div class="days" role="group" aria-label={t('Workdays')} aria-describedby={balNote('days')}>
            {#each WEEKDAYS as day, i (day)}
              <button
                type="button"
                class="day"
                id={i === 0 ? 'set-balance-days' : undefined}
                aria-label={day}
                aria-pressed={form.balance_days.includes(i)}
                onclick={() => {
                  form.balance_days = toggleDay(form.balance_days, i);
                  clearError('balance');
                }}>{WEEKDAYS_SHORT[i]}</button
              >
            {/each}
          </div>
          {#if balFault === 'days'}{@render balanceError()}{/if}
          <div class="break-row">
            <label for="set-balance-from">{t('Counting from')}</label>
            <div class="date-field">
              <TextInput
                id="set-balance-from"
                bind:value={form.balance_from}
                size="sm"
                mono
                placeholder="1.1.2027"
                invalid={balFault === 'from'}
                aria-describedby={balNote('from') ?? 'set-balance-read'}
                oninput={() => clearError('balance')}
              >
                {#snippet trailing()}
                  <button
                    bind:this={balCalBtn}
                    type="button"
                    class="cal"
                    aria-label={t('Choose the date to count from')}
                    aria-haspopup="dialog"
                    aria-expanded={balCal}
                    onclick={() => (balCal = !balCal)}
                  >
                    <Icon name="calendar" size={15} />
                  </button>
                {/snippet}
              </TextInput>
            </div>
            <label for="set-balance-opening_minutes">{t('with a balance of')}</label>
            <div class="break-field">
              <TextInput
                id="set-balance-opening_minutes"
                bind:value={form.balance_opening}
                size="sm"
                mono
                placeholder="0:00"
                invalid={balFault === 'opening_minutes'}
                aria-describedby={balNote('opening_minutes') ?? 'set-balance-read set-balance-hint'}
                oninput={() => clearError('balance')}
              >
                {#snippet trailing()}<span class="unit" aria-hidden="true">h</span>{/snippet}
              </TextInput>
            </div>
          </div>
          {#if balFault === 'from' || balFault === 'opening_minutes'}
            {@render balanceError()}
          {:else}
            <p id="set-balance-read" class="muted small round-example" aria-live="polite">{hoursError(form.balance_opening) || balanceRead(form)}</p>
            <p id="set-balance-hint" class="muted small">{t('Bring a balance from before that day, like 12:15 or -3:30.')}</p>
          {/if}
        {/if}
        {#snippet balanceError()}
          <p id="set-balance-error" class="pay-warning" role="alert"><Icon name="warning" size={13} /> {errors.balance}</p>
        {/snippet}
      </div>
    </GlassCard>

    <!-- Reminders -->
    <GlassCard tag="section" class="card" aria-labelledby="s-remind" padding="20px" radius="lg">
      <div class="card-in" in:fly={{ y: 12, delay: stagger(3, 50) }}>
        <h3 id="s-remind"><Icon name="bell" size={16} /> {t('Reminders')}</h3>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Remind me when the timer is still running')}</div>
            <div class="muted small">{t("Once per shift, again each morning while it's still on, and once when a pause has lasted an hour.")}</div>
          </div>
          <Switch
            label={t('Remind me when the timer is still running')}
            bind:checked={form.remind_long}
            onchange={() => clearError('reminders')}
          />
        </div>
        {#if form.remind_long}
          <div class="break-row">
            <label for="set-remind-hours">{t('After##reminder')}</label>
            <div class="break-field">
              <TextInput
                id="set-remind-hours"
                bind:value={form.remind_hours}
                size="sm"
                mono
                inputmode="numeric"
                maxlength={2}
                invalid={remindFault === 'hours'}
                aria-describedby={remindFault === 'hours' ? 'set-remind-error' : undefined}
                oninput={() => clearError('reminders')}
              />
            </div>
            <span>{t('hours##reminder')}</span>
          </div>
          {#if remindFault === 'hours'}{@render remindError()}{/if}
        {/if}

        <div class="divider"></div>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Remind me to start')}</div>
            <div class="muted small">
              {t("Only while the app is running, 15 minutes after this time, if you haven't started a shift that day.")}
            </div>
          </div>
          <Switch label={t('Remind me to start')} bind:checked={form.remind_start} onchange={() => clearError('reminders')} />
        </div>
        {#if form.remind_start}
          <div class="break-row">
            <label for="set-remind-time">{t('I usually start at')}</label>
            <div class="remind-time">
              <TimeInput
                id="set-remind-time"
                size="sm"
                bind:value={form.remind_time}
                invalid={remindFault === 'time'}
                describedby={remindFault === 'time' ? 'set-remind-error' : undefined}
                onchange={() => clearError('reminders')}
              />
            </div>
          </div>
          <div class="days" role="group" aria-label={t('Days')} aria-describedby={remindFault === 'days' ? 'set-remind-error' : undefined}>
            {#each WEEKDAYS as day, i (day)}
              <button
                type="button"
                class="day"
                id={i === 0 ? 'set-remind-days' : undefined}
                aria-label={day}
                aria-pressed={form.remind_days.includes(i)}
                onclick={() => {
                  form.remind_days = toggleDay(form.remind_days, i);
                  clearError('reminders');
                }}>{WEEKDAYS_SHORT[i]}</button
              >
            {/each}
          </div>
          {#if remindFault === 'time' || remindFault === 'days'}{@render remindError()}{/if}
        {/if}
        {#snippet remindError()}
          <p id="set-remind-error" class="pay-warning" role="alert"><Icon name="warning" size={13} /> {errors.reminders}</p>
        {/snippet}
      </div>
    </GlassCard>

    <!-- Windows: the icon by the clock and starting with Windows -->
    <GlassCard tag="section" class="card" aria-labelledby="s-windows" padding="20px" radius="lg">
      <div class="card-in" in:fly={{ y: 12, delay: stagger(4, 50) }}>
        <h3 id="s-windows"><Icon name="monitor" size={16} /> Windows</h3>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Show an icon by the clock')}</div>
            <div class="muted small">{t('Start, pause and stop from its menu. Saved instantly.')}</div>
          </div>
          <Switch label={t('Show an icon by the clock')} checked={trayIcon} onchange={toggleTrayIcon} />
        </div>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Keep running when I close the window')}</div>
            <div class="muted small">
              {#if trayIcon}
                {t("Quit from the icon's menu. Saved instantly.")}
              {:else}
                {t('Needs the icon by the clock.')}
              {/if}
            </div>
          </div>
          <Switch
            label={t('Keep running when I close the window')}
            checked={$settings.ui_prefs.close_to_tray && trayIcon}
            disabled={!trayIcon}
            onchange={toggleCloseToTray}
          />
        </div>
        {#if autostart.available}
          <div class="switch-row">
            <div>
              <div class="row-title">{t('Start with Windows')}</div>
              <div class="muted small">{t('Starts in the background when you sign in. Saved instantly.')}</div>
            </div>
            <Switch label={t('Start with Windows')} checked={autostart.on} onchange={toggleAutostart} />
          </div>
        {/if}
      </div>
    </GlassCard>

    <!-- Job shifts -->
    <GlassCard tag="section" class="card" aria-labelledby="s-shift" padding="20px" radius="lg">
      <div class="card-in" in:fly={{ y: 12, delay: stagger(5, 50) }}>
        <h3 id="s-shift"><Icon name="list" size={16} /> {t('Job shifts')}</h3>
        <div bind:this={els.default_job_shift}>
          <Field label={t('Default job shift')} forId="set-job" error={errors.default_job_shift} hint={t('Preselected when starting the timer.')}>
            <Combobox
              id="set-job"
              bind:value={form.default_job_shift}
              options={$shifts}
              placeholder={t('None')}
              invalid={!!errors.default_job_shift}
              describedby={describedBy('set-job')}
              onchange={() => clearError('default_job_shift')}
            />
          </Field>
        </div>
        <ShiftManager bind:this={shiftManager} current={form.default_job_shift} onchange={shiftChanged} />
        <Field label={t('Add a shift##type')} forId="set-newshift">
          <div class="add-row">
            <TextInput
              id="set-newshift"
              bind:value={newShift}
              placeholder={t('e.g. Night shift')}
              onkeydown={(e: KeyboardEvent) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  void addShift();
                }
              }}
            />
            <Button variant="secondary" icon="plus" loading={addingShift} disabled={!newShift.trim()} onclick={() => addShift()}>{t('Add')}</Button>
          </div>
        </Field>
        <div class="shift-foot">
          <span class="muted small">{tn($shifts.length, '1 shift in your list', '{n} shifts in your list')}</span>
          <Button variant="ghost" size="sm" icon="external" onclick={openShiftsFile}>{t('Edit shifts.txt')}</Button>
        </div>
      </div>
    </GlassCard>

    <!-- Export -->
    <GlassCard tag="section" class="card" aria-labelledby="s-out" padding="20px" radius="lg">
      <div class="card-in" in:fly={{ y: 12, delay: stagger(6, 50) }}>
        <h3 id="s-out"><Icon name="download" size={16} /> {t('Excel export')}</h3>
        <Segmented label={t('Export format')} bind:value={form.export_format} options={exportOptions} />
        <p class="muted small">{exportOptions.find((o) => o.value === form.export_format)?.hint}</p>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Include pay')}</div>
            <div class="muted small">
              {t('Adds the rate and earnings (€) to Simple timesheets and CSV files.')}
              {#if form.export_format !== 'Full'}{t('The Full timesheet always shows pay.')}{/if}
            </div>
            {#if form.export_format === 'Full'}
              <p class="pay-warning" role="status"><Icon name="warning" size={13} /> {t('The Full timesheet always shows pay.')}</p>
            {/if}
          </div>
          <Switch label={t('Include pay in export')} bind:checked={form.export_include_pay} />
        </div>
        <div class="switch-row">
          <div>
            <div class="row-title">{t('Include names')}</div>
            <div class="muted small">{t('Prints employee and manager names on Full timesheets.')}</div>
          </div>
          <Switch label={t('Include names in export')} bind:checked={form.export_include_names} />
        </div>
        <!-- an error on a name field keeps the fields on screen so it can be fixed -->
        {#if form.export_include_names || errors.employee_name || errors.manager_name}
        <div class="two">
          {#each [{ f: 'employee_name', id: 'set-employee', label: t('Employee name') }, { f: 'manager_name', id: 'set-manager', label: t('Manager name') }] as const as n (n.f)}
            <div bind:this={els[n.f]}>
              <Field label={n.label} forId={n.id} error={errors[n.f]} hint={t('Leave blank for an empty line.')}>
                <TextInput
                  id={n.id}
                  bind:value={form[n.f]}
                  placeholder={t('Blank')}
                  autocomplete="off"
                  invalid={!!errors[n.f]}
                  aria-describedby={describedBy(n.id)}
                  oninput={() => clearError(n.f)}
                />
              </Field>
            </div>
          {/each}
        </div>
        {/if}
      </div>
    </GlassCard>

    <!-- DLC store -->
    <GlassCard tag="section" class="card dlc" aria-labelledby="s-dlc" padding="20px" radius="lg">
      <div class="card-in" in:fly={{ y: 12, delay: stagger(7, 50) }}>
        <h3 id="s-dlc"><Icon name="puzzle" size={16} /> {t('DLC Store')}</h3>
        <div class="dlc-item tone-{dv.tone}">
          <span class="dlc-icon" aria-hidden="true"><Icon name="image" size={22} /></span>
          <div class="dlc-body">
            <div class="dlc-head">
              <span class="row-title">{dv.headline}</span>
              <span class="badge">{dv.badge}</span>
            </div>
            <p class="muted small">{t('Import timesheets from photos or screenshots with Windows built-in OCR.')}</p>
            {#if dv.detail}<p class="detail small">{dv.detail}</p>{/if}
            {#if dv.primary || dv.canRemove}
              <div class="dlc-actions">
                {#if dv.primary}
                  <Button
                    variant="primary"
                    glow
                    icon={dv.primary.action === 'install' ? 'download' : 'refresh'}
                    loading={$dlcBusy === dv.primary.action}
                    disabled={!!$dlcBusy}
                    onclick={() => dv.primary && installDlc(dv.primary.action)}
                  >
                    {dv.primary.label}
                  </Button>
                {/if}
                {#if dv.canRemove}
                  <Button variant="ghost" icon="trash" loading={$dlcBusy === 'remove'} disabled={!!$dlcBusy} onclick={removeDlc}>
                    {t('Remove')}
                  </Button>
                {/if}
              </div>
            {/if}
          </div>
        </div>
      </div>
    </GlassCard>

    <!-- Your data: folder, backups, restore -->
    <DataCard index={8} />

    <!-- Shortcuts -->
    <GlassCard tag="section" class="card wide" aria-labelledby="s-keys" padding="20px" radius="lg">
      <div class="card-in" in:fly={{ y: 12, delay: stagger(8, 50) }}>
        <div class="keys-head">
          <h3 id="s-keys"><Icon name="keyboard" size={16} /> {t('Keyboard shortcuts')}</h3>
          <div class="keys-actions">
            <Button variant="ghost" size="sm" onclick={() => runCommand('help.shortcuts')} tooltip={{ text: t('Open the cheat sheet'), kbd: '?' }}>
              {t('Cheat sheet')}
            </Button>
            <Button variant="ghost" size="sm" aria-expanded={keysOpen} aria-controls="s-keys-list" onclick={() => (keysOpen = !keysOpen)}>
              {t(keysOpen ? 'Hide' : 'Show all ({n})', { n: SHORTCUTS.length })}
              <Icon name={keysOpen ? 'chevron-up' : 'chevron-down'} size={14} />
            </Button>
          </div>
        </div>
        {#if keysOpen}
        <table class="keys" id="s-keys-list">
          <tbody>
            {#each SHORTCUTS as s (s.what)}
              <tr>
                <td class="k">
                  {#each s.keys as k, i (k)}
                    {#if i}<span class="muted small"> / </span>{/if}
                    {#if !s.cmd}<span class="small">{k}</span>{:else}<Kbd keys={k} />{/if}
                  {/each}
                </td>
                <td>{s.what}</td>
              </tr>
            {/each}
          </tbody>
        </table>
        {/if}
      </div>
    </GlassCard>
  </div>
</section>

{#if balCal}
  <CalendarPopover
    anchor={balCalBtn}
    value={parseDateInput(form.balance_from)}
    onpick={(iso) => {
      form.balance_from = rangeText({ from: iso, to: iso });
      clearError('balance');
    }}
    onclose={() => (balCal = false)}
  />
{/if}

<style>
  .keys-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .keys-actions {
    display: flex;
    gap: 4px;
  }
  .settings {
    display: flex;
    flex-direction: column;
    gap: 16px;
    max-width: 1080px;
    margin: 0 auto;
    padding: 4px 4px 32px;
  }
  .top {
    position: sticky;
    top: -4px; /* the scroll container's top padding */
    z-index: 5;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px 12px;
    border-radius: var(--radius-lg);
  }
  h2 {
    flex: 1;
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: var(--fs-lg);
    font-weight: 700;
  }
  .title-icon {
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    border-radius: 10px;
    color: var(--on-accent);
    background: linear-gradient(135deg, var(--accent-strong), var(--accent-strong-2));
    box-shadow: 0 4px 16px var(--accent-glow);
  }
  .unsaved {
    padding: 2px 9px;
    border-radius: var(--radius-pill);
    font-size: var(--fs-xs);
    font-weight: 650;
    color: var(--warning-text);
    background: color-mix(in srgb, var(--amber) 16%, transparent);
  }
  /* Masonry columns: cards of different heights pack without row gaps. */
  .grid {
    columns: 340px;
    column-gap: 16px;
  }
  .grid > :global(.card) {
    break-inside: avoid;
    margin-bottom: 16px;
  }
  /* A margin at the foot of a column is dropped when that column is the
     longest, so the gap above the full-width card is its own. */
  .grid > :global(.card:nth-last-child(2)) {
    margin-bottom: 0;
  }
  .grid :global(.card.wide) {
    column-span: all;
    margin-top: 16px;
  }
  .card-in {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  h3 {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: var(--fs-md);
    font-weight: 700;
    color: var(--text);
  }
  h3 :global(svg) {
    color: var(--accent-text);
  }
  .small {
    font-size: var(--fs-sm);
  }
  .divider {
    height: 1px;
    background: var(--divider);
    margin: 4px 0;
  }
  .about {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  /* top of the splash art (bubble + wizard), framed like the glass cards */
  .wizard {
    display: block;
    flex: none;
    width: 104px;
    aspect-ratio: 1 / 0.68;
    overflow: hidden;
    border-radius: var(--radius-md);
    border: 1px solid var(--glass-border);
    box-shadow: inset 0 1px 0 var(--glass-highlight), 0 6px 24px var(--accent-glow);
  }
  .wizard img {
    display: block;
    width: 100%;
    height: auto;
  }
  .app-name {
    font-weight: 700;
  }
  .check-line:empty {
    display: none;
  }
  .state {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
  }
  .state.ok {
    color: var(--success-text);
  }
  .state.info {
    color: var(--info-text);
  }
  .state.accent {
    color: var(--accent-text);
  }
  .state.bad {
    color: var(--danger-text);
  }
  .link {
    border: 0;
    padding: 0;
    background: none;
    font: inherit;
    font-weight: 650;
    color: var(--accent-text);
    text-decoration: underline;
    cursor: pointer;
  }
  .switch-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    padding: 8px 0;
  }
  .row-title {
    font-weight: 650;
  }
  .settings :global(.pet-name) {
    padding: 0 0 8px;
  }
  .look-row {
    margin-top: 14px;
  }
  .two {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 12px;
  }
  .slider-row {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .target-val {
    min-width: 92px;
    text-align: right;
    font-weight: 650;
  }
  input[type='range'] {
    flex: 1;
    height: 6px;
    border-radius: var(--radius-pill);
    appearance: none;
    background: linear-gradient(
      90deg,
      var(--accent-strong) 0,
      var(--accent-strong-2) var(--p),
      var(--neutral-fill) var(--p)
    );
    cursor: pointer;
  }
  input[type='range']::-webkit-slider-thumb {
    appearance: none;
    width: 18px;
    height: 18px;
    border-radius: 50%;
    background: #fff;
    box-shadow:
      0 0 0 3px var(--accent),
      0 2px 10px var(--accent-glow);
    transition: transform var(--dur-fast) var(--ease-spring);
  }
  input[type='range']:active::-webkit-slider-thumb {
    transform: scale(1.15);
  }
  input[type='range']:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 4px;
  }
  .pay-warning {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-top: 6px;
    font-size: var(--fs-xs);
    line-height: 1.4;
    color: var(--warning-text);
  }
  .round-row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 12px;
  }
  .round-example {
    margin: 0;
  }
  .break-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: var(--fs-sm);
  }
  .break-field {
    width: 88px;
  }
  .date-field {
    width: 140px;
  }
  .cal {
    display: grid;
    place-items: center;
    width: 26px;
    height: 26px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-muted);
    cursor: pointer;
  }
  .cal:hover {
    background: var(--neutral-fill-hover);
    color: var(--text);
  }
  .cal:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 1px;
  }
  .remind-time {
    width: 128px;
  }
  .days {
    display: grid;
    grid-template-columns: repeat(7, minmax(0, 1fr));
    gap: 4px;
    max-width: 400px;
  }
  .day {
    height: 32px;
    padding: 0;
    border: 1px solid var(--field-border);
    border-radius: var(--radius-sm);
    background: var(--field-bg);
    color: var(--text-muted);
    font: inherit;
    font-size: var(--fs-xs);
    font-weight: 600;
    cursor: pointer;
    transition:
      background var(--dur-fast) var(--ease-out),
      color var(--dur-fast) var(--ease-out);
  }
  .day:hover {
    color: var(--text);
    border-color: var(--accent);
  }
  .day[aria-pressed='true'] {
    border-color: transparent;
    background: var(--accent-strong);
    color: var(--on-accent);
  }
  .day:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }
  .unit {
    padding-right: 8px;
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }
  .euro {
    color: var(--text-muted);
    font-weight: 650;
  }
  .add-row {
    display: flex;
    gap: 8px;
  }
  .add-row :global(.text-input),
  .add-row > :global(:first-child) {
    flex: 1;
    min-width: 0;
  }
  .add-row :global(input) {
    min-width: 0;
  }
  .shift-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  .dlc-item {
    display: flex;
    gap: 14px;
  }
  .dlc-icon {
    flex: none;
    display: grid;
    place-items: center;
    width: 48px;
    height: 48px;
    border-radius: 14px;
    color: var(--info-text);
    background: color-mix(in srgb, var(--cyan) 14%, transparent);
  }
  .dlc-body {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .dlc-head {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
  }
  .badge {
    padding: 2px 9px;
    border-radius: var(--radius-pill);
    font-size: var(--fs-xs);
    font-weight: 650;
    color: var(--text-muted);
    background: var(--neutral-fill);
  }
  .tone-ok .badge {
    color: var(--success-text);
    background: color-mix(in srgb, var(--success-text) 14%, transparent);
  }
  .tone-update .badge {
    color: var(--accent-text);
    background: color-mix(in srgb, var(--accent) 16%, transparent);
  }
  .tone-warning .badge,
  .tone-warning .detail {
    color: var(--warning-text);
  }
  .tone-warning .badge {
    background: color-mix(in srgb, var(--amber) 16%, transparent);
  }
  .dlc-actions {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    margin-top: 4px;
  }
  .keys {
    width: 100%;
    margin-top: 8px;
    border-collapse: collapse;
  }
  .keys td {
    padding: 7px 4px;
    border-bottom: 1px solid var(--divider);
  }
  .keys tr:last-child td {
    border-bottom: 0;
  }
  .keys .k {
    width: 40%;
    white-space: nowrap;
  }
</style>
