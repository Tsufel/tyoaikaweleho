<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { absenceText, groupAbsences, kindLabel, rangeText, workdaysText, yearText, yearWorkdays } from '../../lib/absences';
  import { onEvent } from '../../lib/api/events';
  import type { AbsenceRow } from '../../lib/api/types';
  import { isTyping } from '../../lib/focusRefresh';
  import { t } from '../../lib/i18n';
  import { flip } from '../../lib/motion';
  import { todayIso } from '../../lib/stores/app';
  import { askYesNo, openSheet } from '../../lib/stores/confirm';
  import { topModal } from '../../lib/stores/modals';
  import { settings } from '../../lib/stores/settings';
  import { runUndo } from '../../lib/stores/toasts';
  import { restoreFocusLater } from '../../lib/ui/actions';
  import Button from '../../lib/ui/Button.svelte';
  import Icon from '../../lib/ui/Icon.svelte';
  import Modal from '../../lib/ui/Modal.svelte';
  import { absences, absencesError, deleteAbsence, loadAbsences } from './timeOffFlow';
  import TimeOffEdit from './TimeOffEdit.svelte';
  import TimeOffForm from './TimeOffForm.svelte';

  /** Time off: a form to add some, what is coming and what has been. */
  let { firstDay, onclose }: { firstDay: string | null; onclose: (r: null) => void } = $props();

  onMount(() => {
    void loadAbsences();
    return onEvent('data:changed', () => void loadAbsences());
  });

  let form = $state<ReturnType<typeof TimeOffForm>>();
  let saving = $state(false);
  let list = $state<HTMLElement>();
  let showPast = $state(false);

  const today = $derived($todayIso);
  const thisYear = $derived(Number(today.slice(0, 4)));
  const groups = $derived(groupAbsences($absences ?? [], today));
  const pastCount = $derived(groups.past.reduce((n, g) => n + g.rows.length, 0));
  const sums = (year: number) => yearText(year, yearWorkdays($absences ?? [], year, $settings.balance.days));
  /** This year and any later one with time off in it. */
  const totals = $derived.by(() => {
    const last = Math.max(thisYear, ...($absences ?? []).map((a) => Number(a.to.slice(0, 4))));
    return Array.from({ length: last - thisYear + 1 }, (_, i) => sums(thisYear + i)).filter(Boolean);
  });

  let asking = false;
  async function dismiss() {
    if (saving || asking) return;
    if (form?.changed()) {
      asking = true;
      try {
        const discard = await askYesNo(t('Discard this time off?'), t('It has not been added yet.'), {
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

  /** On to the next one. */
  function added(row: AbsenceRow) {
    if (row.to < today) showPast = true;
    document.getElementById('time-off-from')?.focus();
  }

  const buttons = () => [...(list?.querySelectorAll<HTMLButtonElement>('[data-act="delete"]') ?? [])];

  /** After a row is gone: the same spot in the list, or the line that says it
   *  is empty. Not a text field, where Ctrl+Z may be the field's own. */
  function spotAt(i: number): HTMLElement | null {
    const all = buttons();
    return all[Math.min(i, all.length - 1)] ?? list?.querySelector<HTMLElement>('.none') ?? null;
  }

  /** After an edit, which may move a row between Upcoming and Past. */
  const spotOf = (row: AbsenceRow): HTMLElement | null =>
    [...(list?.querySelectorAll('li') ?? [])].find((li) => li.dataset.id === row.id)?.querySelector<HTMLElement>('[data-act="edit"]') ??
    list?.querySelector<HTMLElement>('[data-act="past"]') ??
    null;

  /** Until the sheet opened on top of `own` is gone, and with it its hold on
   *  the focus. */
  const backTo = (own: number | null) =>
    new Promise<void>((resolve) => {
      let off = () => {};
      let done = false;
      off = topModal.subscribe((id) => {
        if (id !== own) return;
        done = true;
        off();
        resolve();
      });
      if (done) off();
    });

  const placeOf = (row: AbsenceRow) => buttons().findIndex((b) => b.closest<HTMLElement>('li')?.dataset.id === row.id);

  async function edit(row: AbsenceRow) {
    const at = placeOf(row);
    const own = $topModal;
    const done = await openSheet<{ row: AbsenceRow }, 'saved' | 'deleted' | null>(TimeOffEdit, { row });
    if (!done) return;
    await backTo(own);
    // after the sheet's own try, which fails when the row's button is new
    restoreFocusLater(done === 'deleted' ? spotAt(at) : spotOf(row), null);
  }

  let deleting = false;
  async function remove(row: AbsenceRow) {
    if (deleting) return;
    deleting = true;
    const at = placeOf(row);
    try {
      if (!(await deleteAbsence(row))) return;
      await tick();
      spotAt(at)?.focus();
    } finally {
      deleting = false;
    }
  }

  /** The app's own Ctrl+Z rests while a sheet is open. In a field with
   *  something typed it is the field's own. */
  function onKey(e: KeyboardEvent) {
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== 'z') return;
    if (isTyping(e.target as Element) && form?.changed()) return;
    if (runUndo()) e.preventDefault();
  }
</script>

{#snippet rows(all: AbsenceRow[], label: string)}
  <ul class="rows" aria-label={label}>
    {#each all as a (a.id)}
      <li data-id={a.id} animate:flip={{ duration: 160 }}>
        <div class="what">
          <span class="when">{rangeText(a)}</span>
          {#if a.from <= today && a.to >= today}<span class="tag">{t('Now')}</span>{/if}
          <span class="more" title={a.note || undefined}>{kindLabel(a.kind)} · {workdaysText(a.workdays)}{a.note ? ` · ${a.note}` : ''}</span>
        </div>
        <Button variant="ghost" size="sm" square icon="edit" label={t('Edit {absence}', { absence: absenceText(a) })} tooltip={t('Edit')} data-act="edit" onclick={() => edit(a)} />
        <Button variant="ghost" size="sm" square icon="trash" label={t('Delete {absence}', { absence: absenceText(a) })} tooltip={t('Delete')} data-act="delete" onclick={() => remove(a)} />
      </li>
    {/each}
  </ul>
{/snippet}

<Modal title={t('Time off')} onclose={dismiss} closeButton initialFocus="#time-off-from">
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="sheet" onkeydown={onKey}>
    <div class="add">
      <TimeOffForm bind:this={form} id="time-off" {firstDay} bind:saving onsaved={added} />
      <div class="add-button"><Button variant="primary" glow icon="plus" type="submit" form="time-off" loading={saving}>{t('Add time off')}</Button></div>
    </div>

    <div class="list" bind:this={list}>
      {#if $absencesError !== null}
        <p class="error" role="alert"><Icon name="warning" size={13} /> {t('Could not read the list. {reason}', { reason: $absencesError })}</p>
      {/if}
      {#if $absences}
        <h3>{t('Upcoming')}</h3>
        {#if groups.upcoming.length}
          {@render rows(groups.upcoming, t('Upcoming time off'))}
        {:else}
          <p class="muted none" tabindex="-1">{t('No time off planned.')}</p>
        {/if}
        {#each totals as line (line)}<p class="muted">{line}</p>{/each}

        {#if pastCount}
          <div>
            <Button variant="ghost" size="sm" icon={showPast ? 'chevron-up' : 'chevron-down'} aria-expanded={showPast} data-act="past" onclick={() => (showPast = !showPast)}>
              {t(showPast ? 'Past ({n})' : 'Show past ({n})', { n: pastCount })}
            </Button>
          </div>
          {#if showPast}
            {#each groups.past as g (g.year)}
              <h3>{g.year}</h3>
              {@render rows(g.rows, t('Time off in {year}', { year: g.year }))}
              {#if g.year < thisYear}
                {@const line = sums(g.year)}
                {#if line}<p class="muted">{line}</p>{/if}
              {/if}
            {/each}
          {/if}
        {/if}
      {/if}
    </div>
  </div>

  {#snippet footer()}
    <Button variant="secondary" disabled={saving} onclick={dismiss}>{t('Close')}</Button>
  {/snippet}
</Modal>

<style>
  .sheet,
  .list {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .sheet {
    gap: 16px;
  }
  .add {
    display: flex;
    flex-direction: column;
    gap: 14px;
    padding-bottom: 16px;
    border-bottom: 1px solid var(--divider);
  }
  .add-button {
    display: flex;
    justify-content: flex-end;
  }
  h3 {
    margin: 0;
    font-size: var(--fs-sm);
    font-weight: 650;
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
    min-height: 44px;
    font-size: var(--fs-sm);
  }
  .rows li + li {
    border-top: 1px solid var(--divider);
  }
  .what {
    display: flex;
    flex: 1;
    flex-wrap: wrap;
    align-items: center;
    gap: 2px 10px;
    min-width: 0;
  }
  .when {
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .more {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--text-muted);
  }
  .tag {
    flex: none;
    padding: 1px 8px;
    border-radius: var(--radius-pill);
    font-size: var(--fs-xs);
    font-weight: 650;
    color: var(--success-text);
    background: color-mix(in srgb, var(--success-text) 14%, transparent);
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
    color: var(--danger-text);
  }
</style>
