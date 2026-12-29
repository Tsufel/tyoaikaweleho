<script lang="ts">
  import { t } from '../../lib/i18n';
  import { withRateFrom } from '../../lib/pay';
  import { dayMonth, formatRate, fromIsoDate, parseDateInput, parsePayRate, toIsoDate } from '../../lib/time';
  import Button from '../../lib/ui/Button.svelte';
  import CalendarPopover from '../../lib/ui/CalendarPopover.svelte';
  import Icon from '../../lib/ui/Icon.svelte';
  import Segmented from '../../lib/ui/Segmented.svelte';
  import TextInput from '../../lib/ui/TextInput.svelte';
  import { payChanged, payHistory, withPayRows, yearError, yearNote, type PayFrom, type SettingsForm } from './settingsLogic';

  /** Under Settings' pay rate: which shifts a new rate counts for, and the
   *  rate history. Everything here is part of the form; Save writes it. */
  let {
    form = $bindable(),
    error = '',
    onedit,
  }: { form: SettingsForm; error?: string; onedit: () => void } = $props();

  const today = toIsoDate(new Date());
  const fromOptions: { value: PayFrom; label: string }[] = [
    { value: 'today', label: t('From today') },
    { value: 'date', label: t('From a date') },
    { value: 'all', label: t('All shifts') },
  ];

  const changed = $derived(payChanged(form));
  const rate = $derived(parsePayRate(form.pay_rate) ?? 0);
  /** What Save would write; null while the rate or its date can't be read.
   *  The list then stays as it was, without its buttons. */
  const draft = $derived(payHistory(form, today));
  const rows = $derived(draft ?? form.pay_rows);
  const nowRow = $derived(rows.reduce((at, r, i) => (r.from <= today ? i : at), 0));

  const day = (iso: string) => {
    const d = fromIsoDate(iso);
    return d ? dayMonth(d, true) : iso;
  };
  /** The first rate also covers every date before its own. */
  const spanDay = (i: number) => day(rows[i === 0 ? 1 : i].from);
  const span = (i: number) => t(i === 0 ? 'Before {day}' : 'From {day}', { day: spanDay(i) });
  const removeLabel = (i: number) =>
    t(i === 0 ? 'Remove {rate}, before {day}' : 'Remove {rate}, from {day}', {
      rate: formatRate(rows[i].rate),
      day: spanDay(i).toLowerCase(),
    });

  const note = $derived.by(() => {
    const money = formatRate(rate);
    if (form.pay_from === 'all') return t('Every shift counts at {money}, the ones already saved too.', { money });
    if (form.pay_from === 'today') return t('Shifts from today on count at {money}. Earlier ones keep their rate.', { money });
    const iso = parseDateInput(form.pay_from_date);
    return iso
      ? t('Shifts from {day} on count at {money}. Earlier ones keep their rate.', { day: day(iso), money })
      : t('Enter the first day of the new rate, e.g. 1.2.2027.');
  });

  // ── Add a change ──
  let adding = $state(false);
  let addDate = $state('');
  let addRate = $state('');
  let addError = $state('');

  function closeAdd() {
    adding = false;
    addDate = addRate = addError = '';
  }

  function add(): boolean {
    const from = parseDateInput(addDate);
    const r = parsePayRate(addRate);
    const dateError = from ? yearError(addDate) : t('Enter a date (e.g. 1.2.2027).');
    if (!from || dateError || r === null) {
      addError = dateError || t('Enter the hourly rate (e.g. 20 or 20,50).');
      document.getElementById(dateError ? 'set-rate-add-date' : 'set-rate-add')?.focus();
      return false;
    }
    form = withPayRows(form, withRateFrom(rows, from, r), today);
    closeAdd();
    onedit();
    return true;
  }

  /** Something is typed in the add row that the form doesn't have yet. */
  export const pending = () => adding && !!(addDate.trim() || addRate.trim());

  /** Save counts as the row's Add. False when the row can't be read. While
   *  the row is hidden, the pay rate above it holds Save up instead. */
  export const commitAdd = (): boolean => !pending() || !draft || add();

  function remove(from: string) {
    form = withPayRows(form, rows.filter((r) => r.from !== from), today);
    onedit();
  }

  function onAddKey(e: KeyboardEvent) {
    if (e.key === 'Enter') {
      e.preventDefault();
      add();
    }
  }

  // ── Calendar, for either date field ──
  let calFor = $state<'from' | 'add' | null>(null);
  let calBtns = $state<Partial<Record<'from' | 'add', HTMLButtonElement>>>({});
  const calValue = $derived(parseDateInput(calFor === 'add' ? addDate : form.pay_from_date));

  function pick(iso: string) {
    if (calFor === 'add') {
      addDate = iso;
      addError = '';
    } else {
      form.pay_from_date = iso;
      onedit();
    }
  }
</script>

{#snippet calButton(which: 'from' | 'add')}
  <button
    bind:this={calBtns[which]}
    type="button"
    class="cal"
    aria-label={t('Choose date')}
    aria-haspopup="dialog"
    aria-expanded={calFor === which}
    onclick={() => (calFor = calFor === which ? null : which)}
  >
    <Icon name="calendar" size={16} />
  </button>
{/snippet}

<div class="pay">
  {#if changed}
    <div class="choice">
      <div class="title">{t('The new rate counts')}</div>
      <div class="controls">
        <Segmented label={t('The new rate counts')} size="sm" bind:value={form.pay_from} options={fromOptions} onchange={onedit} />
        {#if form.pay_from === 'date'}
          <div class="date">
            <TextInput
              id="set-rate-from"
              bind:value={form.pay_from_date}
              size="sm"
              mono
              placeholder="1.2.2027"
              invalid={!!error}
              aria-label={t('First day of the new rate')}
              aria-describedby="set-rate-from-note"
              oninput={onedit}
            >
              {#snippet trailing()}{@render calButton('from')}{/snippet}
            </TextInput>
          </div>
        {/if}
      </div>
      {#if !error}<p id="set-rate-from-note" class="muted" aria-live="polite">{note}</p>{/if}
    </div>
  {/if}
  {#if error}
    <p id="set-rate-from-note" class="error" role="alert"><Icon name="warning" size={13} /> {error}</p>
  {/if}

  {#if rows.length > 1}
    <ul class="rows" aria-label={t('Pay rate history')}>
      {#each rows as r, i (r.from)}
        <li class:now={i === nowRow}>
          <span class="span">{span(i)}</span>
          {#if i === nowRow}<span class="tag">{t('Now##tag')}</span>{:else if r.from > today}<span class="tag later">{t('Later##tag')}</span>{/if}
          <span class="rate num">{formatRate(r.rate)}</span>
          <Button
            variant="ghost"
            size="sm"
            disabled={!draft}
            icon="trash"
            label={removeLabel(i)}
            onclick={() => remove(r.from)}
          />
        </li>
      {/each}
    </ul>
  {/if}

  {#if draft && adding}
    <div class="add" role="group" aria-label={t('Add a rate change')}>
      <div class="date">
        <!-- svelte-ignore a11y_autofocus -->
        <TextInput
          id="set-rate-add-date"
          bind:value={addDate}
          size="sm"
          mono
          autofocus
          placeholder="1.2.2027"
          aria-label={t('First day of the rate')}
          aria-describedby="set-rate-add-note"
          oninput={() => (addError = '')}
          onkeydown={onAddKey}
        >
          {#snippet trailing()}{@render calButton('add')}{/snippet}
        </TextInput>
      </div>
      <div class="add-rate">
        <TextInput
          id="set-rate-add"
          bind:value={addRate}
          size="sm"
          mono
          inputmode="decimal"
          placeholder="€/h"
          aria-label={t('Pay rate (€/hr)')}
          oninput={() => (addError = '')}
          onkeydown={onAddKey}
        />
      </div>
      <Button variant="secondary" size="sm" onclick={add}>{t('Add')}</Button>
      <Button variant="ghost" size="sm" onclick={closeAdd}>{t('Cancel')}</Button>
    </div>
    {#if addError}
      <p id="set-rate-add-note" class="error" role="alert"><Icon name="warning" size={13} /> {addError}</p>
    {:else if yearNote(addDate)}
      <p id="set-rate-add-note" class="muted" aria-live="polite">{yearNote(addDate)}</p>
    {/if}
  {:else if draft}
    <div><Button variant="ghost" size="sm" icon="plus" onclick={() => (adding = true)}>{t('Add a rate change')}</Button></div>
  {/if}
</div>

{#if calFor}
  <CalendarPopover anchor={calBtns[calFor]} value={calValue} onpick={pick} onclose={() => (calFor = null)} />
{/if}

<style>
  .pay {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .choice {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .title {
    font-weight: 650;
  }
  .controls,
  .add {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .date {
    width: 190px;
  }
  .add-rate {
    width: 84px;
  }
  .muted {
    margin: 0;
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }
  .error {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 0;
    font-size: var(--fs-xs);
    line-height: 1.4;
    color: var(--danger-text);
  }
  .rows {
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .rows li {
    display: flex;
    align-items: center;
    gap: 8px;
    min-height: 34px;
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }
  .rows li + li {
    border-top: 1px solid var(--divider);
  }
  .rows .now {
    color: var(--text);
    font-weight: 650;
  }
  .rate {
    margin-left: auto;
    font-variant-numeric: tabular-nums;
  }
  .tag {
    padding: 1px 8px;
    border-radius: var(--radius-pill);
    font-size: var(--fs-xs);
    font-weight: 650;
    color: var(--success-text);
    background: color-mix(in srgb, var(--success-text) 14%, transparent);
  }
  .tag.later {
    color: var(--text-muted);
    background: var(--neutral-fill);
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
    outline: none;
    box-shadow: 0 0 0 3px var(--focus-ring);
  }
</style>
