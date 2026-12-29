<script lang="ts">
  import { untrack } from 'svelte';
  import { ABSENCE_KINDS, datesError, overlapping, rangeText, readDates, takenText, workdaysOf, workdaysText } from '../../lib/absences';
  import type { AbsenceKind, AbsenceRow } from '../../lib/api/types';
  import { t } from '../../lib/i18n';
  import { fade } from '../../lib/motion';
  import { settings } from '../../lib/stores/settings';
  import CalendarPopover from '../../lib/ui/CalendarPopover.svelte';
  import Field from '../../lib/ui/Field.svelte';
  import Icon from '../../lib/ui/Icon.svelte';
  import Segmented from '../../lib/ui/Segmented.svelte';
  import TextInput from '../../lib/ui/TextInput.svelte';
  import { absences, saveAbsence, type AbsenceField } from './timeOffFlow';

  /** The fields of the Time off sheet and of Edit time off. The buttons are
   *  outside: they submit the form by its `id`. Enter saves. */
  let {
    id,
    row = null,
    firstDay = null,
    saving = $bindable(false),
    onsaved,
  }: {
    id: string;
    /** The time off being edited; null adds one. */
    row?: AbsenceRow | null;
    /** What a new one starts from (ISO). */
    firstDay?: string | null;
    saving?: boolean;
    onsaved: (saved: AbsenceRow) => void;
  } = $props();

  const dayText = (iso: string | null) => (iso ? rangeText({ from: iso, to: iso }) : '');
  const blank = (first: string | null = null) => ({ from: dayText(first), to: '', kind: 'holiday' as AbsenceKind, note: '' });
  const start = () =>
    row ? { from: dayText(row.from), to: row.to === row.from ? '' : dayText(row.to), kind: row.kind, note: row.note } : blank(firstDay);

  let init = untrack(start);
  let from = $state(init.from);
  let to = $state(init.to);
  let kind = $state(init.kind);
  let note = $state(init.note);
  let errors = $state<Partial<Record<AbsenceField, string>>>({});
  let saveError = $state<string | null>(null);

  const dates = $derived(readDates(from, to));
  const problem = $derived(datesError(dates));
  const taken = $derived(overlapping($absences ?? [], dates, row?.id));
  /** What the dates come to; nothing while they are half typed. */
  const preview = $derived.by(() => {
    if (problem || !dates.from || !dates.to) return null;
    if (taken) return { text: takenText(taken), warn: true };
    const days = { from: dates.from, to: dates.to };
    return { text: `${rangeText(days)} · ${workdaysText(workdaysOf(days, $settings.balance.days))}`, warn: false };
  });

  const els: Partial<Record<AbsenceField, HTMLInputElement>> = $state({});
  let calBtns = $state<Partial<Record<'from' | 'to', HTMLButtonElement>>>({});
  let cal = $state<'from' | 'to' | null>(null);

  export function changed(): boolean {
    // a kind alone is nothing to lose
    return from.trim() !== init.from || to.trim() !== init.to || note.trim() !== init.note || (!!row && kind !== init.kind);
  }

  function clear(f: AbsenceField) {
    if (errors[f]) errors = { ...errors, [f]: undefined };
    saveError = null;
  }

  function showError(f: AbsenceField, message: string) {
    errors = { [f]: message };
    els[f]?.focus();
    els[f]?.select();
  }

  function pick(iso: string) {
    if (cal === 'from') from = dayText(iso);
    else to = dayText(iso);
    // a first day moved past the last one leaves that behind
    if (cal === 'from' && to && dates.to && dates.to < iso) to = '';
    clear('from');
    clear('to');
  }

  async function submit(e: Event) {
    e.preventDefault();
    if (saving) return;
    // an unchanged edit needs no write
    if (row && !changed()) return onsaved(row);
    if (problem) return showError(problem.field, problem.message);
    if (taken) return showError('from', takenText(taken));
    saving = true;
    saveError = null;
    try {
      // the dates as shown, so Python reads the same years
      const r = await saveAbsence({ ...(row ? { id: row.id } : {}), from: dates.from!, to: dates.to!, kind, note: note.trim() });
      if (r.saved) {
        if (!row) {
          init = blank();
          ({ from, to, kind, note } = init);
          errors = {};
        }
        onsaved(r.saved);
      } else if (r.field === 'kind') saveError = r.message ?? null;
      else if (r.field) showError(r.field, r.message ?? '');
      else if (r.message) saveError = r.message;
    } finally {
      saving = false;
    }
  }
</script>

{#snippet dayField(f: 'from' | 'to', label: string, value: string, set: (v: string) => void, placeholder: string, calendar: string)}
  <Field {label} forId="{id}-{f}" error={errors[f]}>
    <TextInput
      id="{id}-{f}"
      bind:value={() => value, set}
      bind:el={els[f]}
      mono
      {placeholder}
      invalid={!!errors[f]}
      aria-describedby={errors[f] ? `${id}-${f}-note` : `${id}-preview`}
      oninput={() => clear(f)}
    >
      {#snippet trailing()}
        <button
          bind:this={calBtns[f]}
          type="button"
          class="cal"
          aria-label={calendar}
          aria-haspopup="dialog"
          aria-expanded={cal === f}
          onclick={() => (cal = cal === f ? null : f)}
        >
          <Icon name="calendar" size={16} />
        </button>
      {/snippet}
    </TextInput>
  </Field>
{/snippet}

<form {id} class="form" onsubmit={submit} novalidate>
  <div class="dates">
    {@render dayField('from', t('First day'), from, (v) => (from = v), t('e.g. 5.7.'), t('Choose the first day'))}
    {@render dayField('to', t('Last day (optional)'), to, (v) => (to = v), t('e.g. 16.7.'), t('Choose the last day'))}
  </div>
  <p id="{id}-preview" class="preview" class:warn={preview?.warn} aria-live="polite">
    {#if preview}
      <Icon name={preview.warn ? 'warning' : 'calendar'} size={15} /><span>{preview.text}</span>
    {:else}
      <span>{t('Leave the last day empty for one day off.')}</span>
    {/if}
  </p>

  <div class="kind">
    <Segmented bind:value={kind} size="sm" label={t('Kind of time off')} options={ABSENCE_KINDS.map((k) => ({ value: k.kind, label: k.label }))} />
  </div>
  {#if kind === 'flex' && $settings.balance.enabled}
    <p class="preview">{t('A flex day uses up your time balance.')}</p>
  {/if}

  <Field label={t('Note (optional)')} forId="{id}-note" error={errors.note}>
    <TextInput
      id="{id}-note"
      bind:value={note}
      bind:el={els.note}
      maxlength={200}
      placeholder={t('e.g. Lapland')}
      invalid={!!errors.note}
      aria-describedby={errors.note ? `${id}-note-note` : undefined}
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

{#if cal}
  {#key cal}
    <CalendarPopover anchor={calBtns[cal]} value={cal === 'from' ? dates.from : (dates.to ?? dates.from)} onpick={pick} onclose={() => (cal = null)} />
  {/key}
{/if}

<style>
  .form {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .dates {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
  }
  @media (max-width: 420px) {
    .dates {
      grid-template-columns: 1fr;
    }
  }
  /* as wide as its options, not the form */
  .kind {
    max-width: 100%;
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
      color var(--dur-fast) var(--ease-out);
  }
  .cal:hover {
    background: var(--neutral-fill-hover);
    color: var(--text);
  }
  .cal:focus-visible {
    outline: none;
    box-shadow: 0 0 0 3px var(--focus-ring);
  }
  .preview {
    display: flex;
    align-items: center;
    gap: 7px;
    margin: 0;
    min-height: 1.4em;
    color: var(--text-muted);
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
  }
  .preview.warn {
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
