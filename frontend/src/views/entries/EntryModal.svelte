<script lang="ts">
  import { untrack } from 'svelte';
  import { api, runFlow } from '../../lib/api';
  import { autoBreak, minutesText, parseBreak, untypedBreak } from '../../lib/breaks';
  import type { EntryDraft, EntryRow } from '../../lib/api/types';
  import { withCurrent } from '../../lib/jobShifts';
  import { t } from '../../lib/i18n';
  import { fade } from '../../lib/motion';
  import { askYesNo, reportError } from '../../lib/stores/confirm';
  import { viewMonth } from '../../lib/stores/entries';
  import { settings, shifts } from '../../lib/stores/settings';
  import { dateFieldText, durationNote, entryMinutes, parseShiftDate, parseTimeInput } from '../../lib/time';
  import Button from '../../lib/ui/Button.svelte';
  import CalendarPopover from '../../lib/ui/CalendarPopover.svelte';
  import Combobox from '../../lib/ui/Combobox.svelte';
  import Field from '../../lib/ui/Field.svelte';
  import Icon from '../../lib/ui/Icon.svelte';
  import Modal from '../../lib/ui/Modal.svelte';
  import TextInput from '../../lib/ui/TextInput.svelte';
  import TimeInput from '../../lib/ui/TimeInput.svelte';
  import { dateLine, draftChanged, newEntryDraft, type SavedEntry } from './entriesLogic';

  /** Add / edit an entry (v1.3 EditEntryDialog). Enter saves, Esc cancels.
   *  `template` prefills a new entry (Duplicate). `onclose` gets the saved
   *  row and what undoes the save (null when nothing was written). */
  let {
    entry,
    defaultDate,
    template = null,
    onclose,
  }: {
    entry: EntryRow | null;
    defaultDate: string;
    template?: EntryDraft | null;
    onclose: (saved: SavedEntry | null) => void;
  } = $props();

  type FieldName = 'date' | 'job_shift' | 'time_in' | 'time_out' | 'break_minutes' | 'note';

  function initial(): EntryDraft {
    if (entry) {
      return {
        id: entry.id,
        date: entry.date,
        job_shift: entry.job_shift,
        time_in: entry.time_in,
        time_out: entry.time_out,
        note: entry.note ?? '',
      };
    }
    if (template) {
      return { date: template.date, job_shift: template.job_shift, time_in: template.time_in, time_out: template.time_out };
    }
    return newEntryDraft({
      date: defaultDate,
      startTime: $settings.default_start_time,
      targetHours: $settings.ui_prefs.target_hours,
      job: $settings.default_job_shift || $shifts[0] || '',
    });
  }

  const init = initial();
  let date = $state(dateFieldText(init.date));
  let job = $state(init.job_shift);
  let timeIn = $state(init.time_in);
  let timeOut = $state(init.time_out);
  let noteText = $state(init.note ?? '');

  // ── Break: worked out from the times until the user types one ──
  const startBreak = untrack(() => template?.break_minutes ?? 0);
  let breakBy = $state<'times' | 'typed' | 'rule'>(startBreak ? 'typed' : 'times');
  let breakText = $state(String(startBreak || ''));
  let breakTouched = $state(false);
  const gross = $derived.by(() => {
    const [a, b] = [parseTimeInput(timeIn), parseTimeInput(timeOut)];
    return a && b ? entryMinutes(a, b) : 0;
  });
  const sameTimes = $derived(parseTimeInput(timeIn) === init.time_in && (parseTimeInput(timeOut) ?? '') === init.time_out);
  const ruleBreak = $derived(autoBreak(gross, $settings.break_rule));
  const untyped = $derived(untypedBreak(entry, !sameTimes, gross, $settings.break_rule));
  const breakMinutes = $derived(breakBy === 'typed' ? parseBreak(breakText) : breakBy === 'rule' ? ruleBreak : untyped);
  const breakShown = $derived(breakBy === 'typed' ? breakText : String(breakMinutes));

  /** What the draft says about the break: nothing when it's the one the
   *  save works out by itself. */
  function breakDraft(): Pick<EntryDraft, 'break_minutes' | 'break_auto'> {
    if (breakBy === 'rule') return { break_auto: true };
    return breakBy === 'typed' && breakMinutes !== untyped ? { break_minutes: breakMinutes } : {};
  }

  function typeBreak(v: string) {
    breakText = v;
    breakBy = 'typed';
    breakTouched = true;
    clear('break_minutes');
  }

  function useRule() {
    breakBy = 'rule';
    breakTouched = true;
    clear('break_minutes');
    els.break_minutes?.focus();
  }
  let errors = $state<Partial<Record<FieldName, string>>>({});
  let saveError = $state<string | null>(null);
  let saving = $state(false);

  const current = (): EntryDraft => ({ date, job_shift: job, time_in: timeIn, time_out: timeOut, note: noteText });
  const breakChanged = () => breakTouched && (!!template || Object.keys(breakDraft()).length > 0);
  const changed = () => draftChanged(init, current()) || breakChanged();
  let asking = false;

  /** Esc / × / Cancel; ignored while a save is in flight. Typed changes
   *  are only thrown away after a yes. */
  async function dismiss() {
    if (saving || asking) return;
    if (changed()) {
      asking = true;
      try {
        const discard = await askYesNo(t('Discard changes?'), t('What you typed in this shift will be lost.'), {
          icon: 'warning',
          yes: t('Discard'),
          no: t('Keep editing'),
          default: 'no',
          danger: true,
        });
        if (!discard) return;
      } finally {
        asking = false;
      }
    }
    onclose(null);
  }
  let calOpen = $state(false);
  let calBtn = $state<HTMLButtonElement>();
  const els: Partial<Record<FieldName, HTMLInputElement>> = $state({});

  const note = $derived(durationNote(timeIn, timeOut, breakMinutes));
  const dateIso = $derived(parseShiftDate(date));
  const line = $derived(dateLine(date, new Date(), $viewMonth));
  /** The line for screen readers: said once the date is there, not at each key. */
  let spoken = $state('');
  const speakDate = () => (spoken = line?.text ?? '');

  function pickDate(iso: string) {
    date = dateFieldText(iso);
    clear('date');
    speakDate();
  }

  function clear(f: FieldName) {
    if (errors[f]) errors = { ...errors, [f]: undefined };
  }

  function showError(f: FieldName, message: string) {
    errors = { [f]: message };
    els[f]?.focus();
    els[f]?.select();
  }

  async function save(e?: Event) {
    e?.preventDefault();
    if (saving) return;
    // an unchanged edit needs no write (and no backup rotation)
    if (entry && !changed()) {
      onclose({ entry, undo: null });
      return;
    }
    if (Number.isNaN(breakMinutes)) {
      showError('break_minutes', t('Break must be whole minutes (e.g. 30).'));
      return;
    }
    saving = true;
    saveError = null;
    const draft: EntryDraft = { date: dateIso ?? date, job_shift: job.trim(), time_in: timeIn, time_out: timeOut, note: noteText.trim(), ...breakDraft() };
    if (entry) draft.id = entry.id;
    try {
      const r = await runFlow((c) => api.save_entry(draft, c));
      if (r.ok) {
        if (r.status === 'saved' && r.entry) onclose({ entry: r.entry, undo: r.token ? { token: r.token, before: r.before ?? null } : null });
        return;
      }
      if (r.status === 'invalid') {
        const f = (['date', 'job_shift', 'time_in', 'time_out', 'break_minutes', 'note'] as const).find((x) => x === r.field);
        if (f) showError(f, r.message);
        else await reportError(r, t('Invalid input'));
      } else if (r.status === 'error') {
        if (r.error.code === 'internal') await reportError(r);
        else saveError = t('{reason}\n\nNothing you typed was lost — press Save again.', { reason: r.error.message });
      }
    } finally {
      saving = false;
    }
  }
</script>

<Modal title={t(entry ? 'Edit shift' : template ? 'Duplicate shift' : 'Add shift')} icon={entry ? 'info' : 'success'} onclose={dismiss} closeButton initialFocus="#em-date">
  <form id="entry-form" class="form" onsubmit={save} novalidate>
    <Field label={t('Date')} forId="em-date" error={errors.date} hint={t('e.g. 2026-09-23 or 23.9.')}>
      <TextInput
        id="em-date"
        bind:value={date}
        bind:el={els.date}
        mono
        invalid={!!errors.date}
        aria-describedby="em-date-note em-date-hint"
        oninput={() => clear('date')}
        onchange={speakDate}
      >
        {#snippet trailing()}
          <button
            bind:this={calBtn}
            type="button"
            class="cal"
            aria-label={t('Choose date')}
            aria-haspopup="dialog"
            aria-expanded={calOpen}
            onclick={() => (calOpen = !calOpen)}
          >
            <Icon name="calendar" size={16} />
          </button>
        {/snippet}
      </TextInput>
      {#if !errors.date}
        <p id="em-date-hint" class="date-hint" class:note={line?.note}>
          {#if line}<Icon name={line.note ? 'info' : 'calendar'} size={14} /><span>{line.text}</span>{/if}
        </p>
      {/if}
      <span class="sr-only" role="status">{spoken}</span>
    </Field>

    <Field label={t('Job / Shift')} forId="em-job" error={errors.job_shift}>
      <Combobox
        id="em-job"
        bind:value={job}
        bind:el={els.job_shift}
        options={withCurrent($shifts, init.job_shift)}
        allowCustom
        label={t('Job / Shift')}
        invalid={!!errors.job_shift}
        describedby={errors.job_shift ? 'em-job-note' : undefined}
        onchange={() => clear('job_shift')}
      />
    </Field>

    <div class="times">
      <Field label={t('Time In (HH:MM)')} forId="em-in" error={errors.time_in}>
        <TimeInput
          id="em-in"
          bind:value={timeIn}
          bind:el={els.time_in}
          label={t('Time In')}
          invalid={!!errors.time_in}
          describedby={errors.time_in ? 'em-in-note' : 'em-duration'}
          onchange={() => clear('time_in')}
        />
      </Field>
      <Field label={t('Time Out (HH:MM)')} forId="em-out" error={errors.time_out}>
        <TimeInput
          id="em-out"
          bind:value={timeOut}
          bind:el={els.time_out}
          label={t('Time Out')}
          invalid={!!errors.time_out}
          describedby={errors.time_out ? 'em-out-note' : 'em-duration'}
          onchange={() => clear('time_out')}
        />
      </Field>
    </div>

    <p id="em-duration" class="duration num" class:warning={note.tone === 'warning'} aria-live="polite">
      {#if note.tone === 'warning'}<Icon name="warning" size={15} />{:else}<Icon name="clock" size={15} />{/if}
      <span>{note.text}</span>
    </p>

    <Field label={t('Unpaid break (minutes)')} forId="em-break" error={errors.break_minutes}>
      <div class="break-row">
        <div class="break-field">
          <TextInput
            id="em-break"
            bind:value={() => breakShown, typeBreak}
            bind:el={els.break_minutes}
            mono
            inputmode="numeric"
            maxlength={4}
            placeholder="0"
            invalid={!!errors.break_minutes}
            aria-describedby={errors.break_minutes ? 'em-break-note' : 'em-duration'}
          />
        </div>
        {#if $settings.break_rule.enabled && gross > 0 && breakMinutes !== ruleBreak}
          <Button variant="ghost" size="sm" onclick={useRule}>
            {ruleBreak ? t('Use the automatic break ({break})', { break: minutesText(ruleBreak) }) : t('Use the automatic break (none)')}
          </Button>
        {/if}
      </div>
    </Field>

    <Field label={t('Note (optional)')} forId="em-note" error={errors.note}>
      <TextInput
        id="em-note"
        bind:value={noteText}
        bind:el={els.note}
        maxlength={200}
        placeholder={t('e.g. Covered for Sam')}
        invalid={!!errors.note}
        aria-describedby={errors.note ? 'em-note-note' : undefined}
        oninput={() => clear('note')}
      />
    </Field>

    {#if saveError}
      <div class="save-error" role="alert" transition:fade={{ duration: 160 }}>
        <Icon name="error" size={16} />
        <p>{saveError}</p>
      </div>
    {/if}
  </form>

  {#snippet footer()}
    <Button variant="secondary" disabled={saving} onclick={dismiss}>{t('Cancel')}</Button>
    <Button variant="primary" glow icon="check" type="submit" form="entry-form" loading={saving}>{t('Save')}</Button>
  {/snippet}
</Modal>

{#if calOpen}
  <CalendarPopover anchor={calBtn} value={dateIso} onpick={pickDate} onclose={() => (calOpen = false)} />
{/if}

<style>
  .form {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .times {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
  }
  @media (max-width: 420px) {
    .times {
      grid-template-columns: 1fr;
    }
  }
  .cal {
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-muted);
    cursor: pointer;
    transition:
      background var(--dur-fast) var(--ease-out),
      color var(--dur-fast) var(--ease-out),
      transform var(--dur-fast) var(--ease-out);
  }
  .cal:hover {
    background: var(--neutral-fill-hover);
    color: var(--text);
  }
  .cal:active {
    transform: scale(0.94);
  }
  .cal:focus-visible {
    outline: none;
    box-shadow: 0 0 0 3px var(--focus-ring);
  }
  .duration {
    display: flex;
    align-items: center;
    gap: 7px;
    margin: 0;
    min-height: 1.4em;
    color: var(--text-muted);
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
    white-space: pre-wrap;
  }
  .date-hint {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 0;
    /* also without a date: the form below doesn't jump */
    min-height: 1.4em;
    line-height: 1.4;
    color: var(--text-muted);
    font-size: var(--fs-xs);
  }
  .date-hint.note {
    color: var(--accent-text);
  }
  .break-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .break-field {
    width: 110px;
  }
  .duration.warning {
    color: var(--warning-text);
    font-weight: 600;
  }
  .save-error {
    display: flex;
    gap: 10px;
    align-items: flex-start;
    padding: 10px 12px;
    border-radius: var(--radius-md);
    border: 1px solid color-mix(in srgb, var(--danger) 45%, transparent);
    background: color-mix(in srgb, var(--danger) 12%, transparent);
    color: var(--danger-text);
    font-size: var(--fs-sm);
  }
  .save-error p {
    margin: 0;
    white-space: pre-wrap;
  }
</style>
