<script lang="ts">
  import { tick } from 'svelte';
  import { rangeText } from '../../lib/absences';
  import type { Supplement } from '../../lib/api/types';
  import { t } from '../../lib/i18n';
  import {
    PUBLIC_HOLIDAYS,
    SUPPLEMENTS_MAX,
    SUPPLEMENT_NAME_MAX,
    SUPPLEMENT_STARTERS,
    amountText,
    cleanSupplement,
    daysText,
    hoursText,
    parseAmount,
    spanText,
    supplementProblem,
    type SupplementField,
  } from '../../lib/supplements';
  import { parseDateInput, parseTimeInput, toIsoDate, WEEKDAYS, WEEKDAYS_SHORT } from '../../lib/time';
  import Button from '../../lib/ui/Button.svelte';
  import CalendarPopover from '../../lib/ui/CalendarPopover.svelte';
  import Icon from '../../lib/ui/Icon.svelte';
  import Menu from '../../lib/ui/Menu.svelte';
  import Segmented from '../../lib/ui/Segmented.svelte';
  import TextInput from '../../lib/ui/TextInput.svelte';
  import TimeInput from '../../lib/ui/TimeInput.svelte';
  import { toggleDay, yearError, yearNote, type SettingsForm } from './settingsLogic';

  /** Under Settings' pay rate: evening, weekend and holiday supplements.
   *  Everything here is part of the form; Save writes it. */
  let {
    form = $bindable(),
    error = '',
    onedit,
  }: { form: SettingsForm; error?: string; onedit: () => void } = $props();

  /** A rule as it's typed. */
  interface Typed {
    name: string;
    days: number[];
    from: string;
    to: string;
    unit: Supplement['unit'];
    amount: string;
    since: string;
    until: string;
  }

  const today = toIsoDate(new Date());
  const dateText = (iso: string) => rangeText({ from: iso, to: iso });
  const unitOptions: { value: Supplement['unit']; label: string }[] = [
    { value: 'eur', label: '€/h' },
    { value: 'percent', label: t('% of pay') },
  ];
  const starterItems = SUPPLEMENT_STARTERS.map((s) => ({ id: s.id, label: s.label }));

  // ── The one rule being added or changed ──
  /** Its place in the list, 'new', or null when nothing is open. */
  let editing = $state<number | 'new' | null>(null);
  let typed = $state<Typed>({ name: '', days: [], from: '', to: '', unit: 'eur', amount: '', since: '', until: '' });
  /** `typed` as it was when it opened. */
  let opened = '';
  let fault = $state<{ field: SupplementField; message: string } | null>(null);

  let root = $state<HTMLElement>();
  let addBtn = $state<HTMLButtonElement>();
  let menuOpen = $state(false);

  const focusField = (field: SupplementField) => document.getElementById(`set-supp-${field}`)?.focus();

  function open(at: number | 'new', rule: Typed, field: SupplementField) {
    typed = rule;
    opened = JSON.stringify(rule);
    fault = null;
    editing = at;
    void tick().then(() => focusField(field));
  }

  function start(id: string) {
    const s = SUPPLEMENT_STARTERS.find((x) => x.id === id);
    if (!s) return;
    // from today, so a new rule never changes what past shifts earned unasked
    const rule: Typed = { ...s, days: [...s.days], unit: 'eur', amount: '', since: dateText(today), until: '' };
    open('new', rule, s.name ? 'amount' : 'name');
  }

  function edit(i: number) {
    const r = form.supplements[i];
    open(
      i,
      {
        ...r,
        days: [...r.days],
        amount: String(r.amount),
        since: dateText(r.since),
        until: r.until === null ? '' : dateText(r.until),
      },
      'name',
    );
  }

  /** Back to the button that opened the editor. */
  async function close() {
    const at = editing;
    editing = null;
    fault = null;
    await tick();
    const btn = at === 'new' ? addBtn : root?.querySelector<HTMLButtonElement>(`[data-rule="${at}"] button`);
    (btn ?? addBtn)?.focus();
  }

  const read = (from: Typed): Supplement => ({
    name: from.name,
    days: [...from.days],
    from: parseTimeInput(from.from) ?? '',
    to: parseTimeInput(from.to) ?? '',
    unit: from.unit,
    amount: parseAmount(from.amount) ?? NaN,
    since: parseDateInput(from.since) ?? '',
    until: from.until.trim() ? (parseDateInput(from.until) ?? '') : null,
  });

  /** A date whose year has to be asked for. */
  function unclearDate(): typeof fault {
    for (const field of ['since', 'until'] as const) {
      const message = yearError(typed[field]);
      if (message) return { field, message };
    }
    return null;
  }

  function done(): boolean {
    if (editing === null) return true;
    const rule = read(typed);
    let problem = supplementProblem(rule);
    // the wrong year is also why the last day would come before the first
    if (!problem || problem.field === 'since' || problem.field === 'until') problem = unclearDate() ?? problem;
    if (problem) {
      // focus first: a time field that loses it reports a change, which
      // would clear the error again
      focusField(problem.field);
      fault = problem;
      return false;
    }
    const clean = cleanSupplement(rule);
    form.supplements =
      editing === 'new' ? [...form.supplements, clean] : form.supplements.map((r, i) => (i === editing ? clean : r));
    onedit();
    void close();
    return true;
  }

  const changed = () => JSON.stringify(typed) !== opened;

  /** The open editor holds something the form doesn't have yet. */
  export const pending = () => editing !== null && changed();

  /** Save counts as the editor's own button. False when the rule can't be
   *  read. A new one is never dropped, even if only its starter was picked. */
  export const commitAdd = (): boolean => editing === null || (editing !== 'new' && !changed()) || done();

  function remove(i: number) {
    form.supplements = form.supplements.filter((_, at) => at !== i);
    onedit();
    void tick().then(() => addBtn?.focus());
  }

  function touch(...fields: SupplementField[]) {
    if (fault && fields.includes(fault.field)) fault = null;
    onedit();
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Enter' && e.target instanceof HTMLInputElement) {
      e.preventDefault();
      done();
    }
  }

  const describe = (field: SupplementField) => (fault?.field === field ? 'set-supp-error' : undefined);

  // ── Calendar, for either date field ──
  let calFor = $state<'since' | 'until' | null>(null);
  let calBtns = $state<Partial<Record<'since' | 'until', HTMLButtonElement>>>({});

  function pick(iso: string) {
    if (!calFor) return;
    typed[calFor] = dateText(iso);
    touch('since', 'until');
  }
</script>

{#snippet dateField(which: 'since' | 'until', label: string, choose: string)}
  <label for="set-supp-{which}">{label}</label>
  <div class="date">
    <TextInput
      id="set-supp-{which}"
      bind:value={typed[which]}
      size="sm"
      mono
      placeholder={which === 'since' ? '1.1.2027' : t('Optional')}
      invalid={fault?.field === which}
      aria-describedby={describe(which) ?? `set-supp-${which}-read`}
      oninput={() => touch('since', 'until')}
    >
      {#snippet trailing()}
        <button
          bind:this={calBtns[which]}
          type="button"
          class="cal"
          aria-label={choose}
          aria-haspopup="dialog"
          aria-expanded={calFor === which}
          onclick={() => (calFor = calFor === which ? null : which)}
        >
          <Icon name="calendar" size={16} />
        </button>
      {/snippet}
    </TextInput>
  </div>
  {#if yearNote(typed[which]) && fault?.field !== which}
    <p id="set-supp-{which}-read" class="muted under" aria-live="polite">{yearNote(typed[which])}</p>
  {/if}
{/snippet}

{#snippet dayChip(day: number, label: string, short: string)}
  <button
    type="button"
    class="day"
    class:holidays={day === PUBLIC_HOLIDAYS}
    id={day === 0 ? 'set-supp-days' : undefined}
    aria-label={label}
    aria-pressed={typed.days.includes(day)}
    onclick={() => {
      typed.days = toggleDay(typed.days, day);
      touch('days');
    }}>{short}</button
  >
{/snippet}

{#snippet editor()}
  <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
  <div
    class="editor"
    role="group"
    aria-label={t(editing === 'new' ? 'Add a supplement' : 'Change the supplement')}
    onkeydown={onKey}
  >
    <label for="set-supp-name">{t('Name')}</label>
    <TextInput
      id="set-supp-name"
      bind:value={typed.name}
      size="sm"
      maxlength={SUPPLEMENT_NAME_MAX}
      invalid={fault?.field === 'name'}
      aria-describedby={describe('name')}
      oninput={() => touch('name')}
    />

    <span class="top">{t('Days')}</span>
    <div class="days" role="group" aria-label={t('Days')} aria-describedby={describe('days')}>
      {#each WEEKDAYS as day, i (day)}{@render dayChip(i, day, WEEKDAYS_SHORT[i])}{/each}
      {@render dayChip(PUBLIC_HOLIDAYS, t('Public holidays'), t('Public holidays'))}
    </div>

    <span>{t('Hours##times')}</span>
    <div class="line hours">
      <div class="time">
        <TimeInput
          id="set-supp-from"
          label={t('From##time')}
          size="sm"
          bind:value={typed.from}
          invalid={fault?.field === 'from'}
          describedby={describe('from') ?? 'set-supp-hours'}
          onchange={() => touch('from')}
        />
      </div>
      <span aria-hidden="true">–</span>
      <div class="time">
        <TimeInput
          id="set-supp-to"
          label={t('To##time')}
          size="sm"
          bind:value={typed.to}
          invalid={fault?.field === 'to'}
          describedby={describe('to') ?? 'set-supp-hours'}
          onchange={() => touch('to')}
        />
      </div>
    </div>
    <p id="set-supp-hours" class="muted under">{t('Can run past midnight. 00:00–00:00 is the whole day.')}</p>

    <label for="set-supp-amount">{t('Amount')}</label>
    <div class="line">
      <div class="amount">
        <TextInput
          id="set-supp-amount"
          bind:value={typed.amount}
          size="sm"
          mono
          inputmode="decimal"
          invalid={fault?.field === 'amount'}
          aria-describedby={describe('amount')}
          oninput={() => touch('amount')}
        />
      </div>
      <Segmented label={t('Unit')} size="sm" bind:value={typed.unit} options={unitOptions} onchange={() => touch('amount')} />
    </div>

    {@render dateField('since', t('First day'), t('Choose the first day'))}
    {@render dateField('until', t('Last day'), t('Choose the last day'))}

    {#if fault}
      <p id="set-supp-error" class="error wide" role="alert"><Icon name="warning" size={13} /> {fault.message}</p>
    {/if}
    {#if editing !== 'new'}
      <p class="muted wide">
        {t('Past shifts are counted again too. For a new amount from some day on, give this one a last day and add another.')}
      </p>
    {/if}
    <div class="line wide">
      <Button variant="secondary" size="sm" onclick={done}>{t(editing === 'new' ? 'Add' : 'Done')}</Button>
      <Button variant="ghost" size="sm" onclick={() => void close()}>{t('Cancel')}</Button>
    </div>
  </div>
{/snippet}

<div class="supplements" bind:this={root}>
  <div>
    <div class="title">{t('Supplements')}</div>
    <p class="muted">{t('Extra pay for evenings, weekends or holidays, on top of the pay rate. Ones that overlap add up.')}</p>
  </div>

  {#if error}
    <p class="error" role="alert"><Icon name="warning" size={13} /> {error}</p>
  {/if}

  {#if form.supplements.length}
    <ul class="rows" aria-label={t('Supplements')}>
      {#each form.supplements as r, i (i)}
        <li data-rule={i}>
          {#if editing === i}
            {@render editor()}
          {:else}
            <div class="what">
              <div class="name">
                <span>{r.name}</span>
                {#if r.since > today}<span class="tag">{t('Later##tag')}</span>{:else if r.until !== null && r.until < today}<span class="tag"
                    >{t('Ended')}</span
                  >{/if}
              </div>
              <div class="muted">{daysText(r.days)}, {hoursText(r)}</div>
              <div class="muted">{spanText(r)}</div>
            </div>
            <span class="sum">{amountText(r)}</span>
            <Button variant="ghost" size="sm" icon="edit" label={t('Change {name}', { name: r.name })} disabled={editing !== null} onclick={() => edit(i)} />
            <Button variant="ghost" size="sm" icon="trash" label={t('Remove {name}', { name: r.name })} disabled={editing !== null} onclick={() => remove(i)} />
          {/if}
        </li>
      {/each}
    </ul>
  {/if}

  {#if editing === 'new'}
    {@render editor()}
  {:else if editing === null && form.supplements.length < SUPPLEMENTS_MAX}
    <div>
      <Button
        bind:el={addBtn}
        variant="ghost"
        size="sm"
        icon="plus"
        aria-haspopup="menu"
        aria-expanded={menuOpen}
        onclick={() => (menuOpen = !menuOpen)}>{t('Add a supplement')}</Button
      >
    </div>
  {/if}

  {#if editing !== null || form.supplements.length}
    <p class="muted">
      {t(
        'Check the days, hours and amounts in your own collective agreement. Public holidays here also cover Christmas Eve and Midsummer Eve.',
      )}
    </p>
  {/if}
</div>

{#if menuOpen}
  <Menu anchor={addBtn} items={starterItems} label={t('Add a supplement')} onselect={start} onclose={() => (menuOpen = false)} />
{/if}

{#if calFor}
  <CalendarPopover
    anchor={calBtns[calFor]}
    value={parseDateInput(typed[calFor])}
    onpick={pick}
    onclose={() => (calFor = null)}
  />
{/if}

<style>
  .supplements {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .title {
    font-weight: 650;
  }
  .muted {
    margin: 0;
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }
  .rows {
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .rows li {
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 6px 0;
  }
  .rows li + li {
    border-top: 1px solid var(--divider);
  }
  .what {
    flex: 1;
    min-width: 0;
  }
  .name {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: var(--fs-sm);
    font-weight: 650;
  }
  .name > :first-child {
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .sum {
    margin: 0 4px;
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .tag {
    flex: none;
    padding: 1px 8px;
    border-radius: var(--radius-pill);
    font-size: var(--fs-xs);
    color: var(--text-muted);
    background: var(--neutral-fill);
  }
  .editor {
    flex: 1;
    min-width: 0;
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    align-items: center;
    gap: 8px 12px;
    font-size: var(--fs-sm);
  }
  .editor .top {
    align-self: start;
    margin-top: 7px;
  }
  .editor .wide {
    grid-column: 1 / -1;
  }
  .editor .under {
    grid-column: 2;
    margin-top: -4px;
    font-size: var(--fs-xs);
  }
  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .hours {
    gap: 6px;
  }
  /* narrower than a time field is by itself: two fit beside the label */
  .time :global(.time-input) {
    width: 100px;
  }
  .amount {
    width: 84px;
  }
  .date {
    max-width: 190px;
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
  .day.holidays {
    grid-column: 1 / -1;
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
  .error {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 0;
    font-size: var(--fs-xs);
    line-height: 1.4;
    color: var(--danger-text);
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
