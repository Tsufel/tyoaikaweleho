<script lang="ts">
  import { tick } from 'svelte';
  import type { IsoDate, MonthData } from '../../lib/api/types';
  import { t, tn } from '../../lib/i18n';
  import Icon from '../../lib/ui/Icon.svelte';
  import { hiddenMonths, hideMonth, missingDayText, openDays, SHOWN_DAYS } from './missingDays';

  /** The month's workdays without a shift, each a button that adds one. */
  let {
    month,
    onadd,
    onhide,
  }: {
    month: MonthData;
    onadd: (iso: IsoDate) => void;
    /** Hidden for this month: the button that had the focus is gone. */
    onhide?: () => void;
  } = $props();

  let all = $state(false);
  let list = $state<HTMLElement>();
  const days = $derived(openDays(month, $hiddenMonths));
  const shown = $derived(all ? days : days.slice(0, SHOWN_DAYS));

  async function showAll() {
    all = true;
    await tick();
    list?.querySelectorAll<HTMLElement>('.day')[SHOWN_DAYS]?.focus();
  }

  function hide() {
    hideMonth(month);
    onhide?.();
  }
</script>

{#if days.length}
  <div class="missing" role="group" aria-labelledby="missing-label" bind:this={list}>
    <Icon name="info" size={15} />
    <span id="missing-label">{tn(days.length, 'No shift saved for', 'No shift saved for##days')}</span>
    {#each shown as iso (iso)}
      <button type="button" class="day num" aria-haspopup="dialog" aria-label={t('Add a shift on {date}', { date: missingDayText(iso) })} onclick={() => onadd(iso)}>
        {missingDayText(iso)}
      </button>
    {/each}
    {#if shown.length < days.length}
      <button type="button" class="quiet" onclick={showAll}>{t('+{n} more', { n: days.length - shown.length })}</button>
    {/if}
    <button type="button" class="quiet hide" onclick={hide}>{t('Hide for this month')}</button>
  </div>
{/if}

<style>
  .missing {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 5px 7px;
    margin: 0 0 8px;
    padding: 5px 10px;
    border-radius: var(--radius-sm);
    background: var(--neutral-fill);
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }
  .missing > :global(svg) {
    flex: none;
  }
  button {
    min-height: 26px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-muted);
    font: inherit;
    cursor: pointer;
    transition:
      background var(--dur-fast) var(--ease-out),
      color var(--dur-fast) var(--ease-out);
  }
  .day {
    padding: 2px 9px;
    border: 1px solid var(--glass-border);
    color: var(--text);
    font-weight: 550;
    white-space: nowrap;
  }
  .quiet {
    padding: 2px 6px;
  }
  .hide {
    margin-left: auto;
  }
  button:hover {
    background: var(--neutral-fill-hover);
    color: var(--text);
  }
  button:focus-visible {
    outline: none;
    box-shadow: 0 0 0 3px var(--focus-ring);
  }
</style>
