<script lang="ts">
  // Settings → Time balance as a card: worked hours against the target, kept
  // running since the start date (balance.py), whatever range Stats shows.
  // Only there while it's switched on; a failed load leaves it out.
  import { onMount } from 'svelte';
  import { api, onEvent } from '../../lib/api';
  import type { BalanceData, BalancePart } from '../../lib/api/types';
  import { rangeText } from '../../lib/absences';
  import { signedText } from '../../lib/balance';
  import { minutesText } from '../../lib/breaks';
  import { fly } from '../../lib/motion';
  import { settings } from '../../lib/stores/settings';
  import { timer } from '../../lib/stores/timer';
  import { toIsoDate } from '../../lib/time';
  import Button from '../../lib/ui/Button.svelte';
  import GlassCard from '../../lib/ui/GlassCard.svelte';

  const SHOWN = 3;

  let data = $state<BalanceData | null>(null);
  let all = $state(false);
  let seq = 0;

  async function load() {
    const mine = ++seq;
    try {
      const r = await api.get_balance();
      if (mine === seq && r?.ok) data = r.data;
    } catch {
      // keep what we had
    }
  }

  const rule = $derived(JSON.stringify($settings.balance));
  const running = $derived($timer.running);
  $effect(() => {
    void rule;
    void running; // a stopped shift counts
    if ($settings.balance.enabled) void load();
    else data = null;
  });
  onMount(() => {
    const reload = () => $settings.balance.enabled && void load();
    const offs = [onEvent('data:changed', reload), onEvent('timer:changed', reload)];
    return () => offs.forEach((f) => f());
  });

  const day = (iso: string) => rangeText({ from: iso, to: iso });
  const today = $derived(data ? toIsoDate(new Date()) : '');
  const ahead = $derived(!!data && data.from > today);
  /** Newest first. */
  const months = $derived(data ? [...data.months].reverse() : []);
  const parts = $derived(
    data
      ? [
          { label: 'This week', part: data.week },
          { label: 'This month', part: data.month },
        ]
      : [],
  );
  const diff = (p: BalancePart) => signedText(p.worked - p.target);
</script>

{#if data?.enabled}
  <div in:fly={{ y: 16 }}>
    <GlassCard tag="section" padding="18px 20px" aria-labelledby="stats-balance">
      <div class="head">
        <h3 id="stats-balance">Time balance</h3>
        <span class="sub">
          {#if ahead}Counting starts {day(data.from)}{:else}{day(data.from)} to {data.as_of === today ? 'today' : 'yesterday'}{/if}
        </span>
      </div>
      <div class="figures">
        <p class="now tn">{signedText(data.balance_minutes)}</p>
        {#if !ahead}
          <dl>
            {#each parts as p (p.label)}
              <div>
                <dt>{p.label}</dt>
                <dd class="tn"><b>{diff(p.part)}</b></dd>
                <dd class="sub tn">{minutesText(p.part.worked)} of {minutesText(p.part.target)}</dd>
              </div>
            {/each}
          </dl>
        {/if}
      </div>

      {#if months.length}
        <table class="tn">
          <thead>
            <tr><th scope="col">Month</th><th scope="col">Worked</th><th scope="col">Target</th><th scope="col">Change</th><th scope="col">Balance</th></tr>
          </thead>
          <tbody>
            {#each all ? months : months.slice(0, SHOWN) as m (m.key)}
              <tr>
                <th scope="row">{m.label}</th>
                <td>{minutesText(m.worked)}</td>
                <td>{minutesText(m.target)}</td>
                <td>{diff(m)}</td>
                <td>{signedText(m.balance)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
        {#if months.length > SHOWN}
          <div class="more">
            <Button variant="ghost" size="sm" icon={all ? 'chevron-up' : 'chevron-down'} aria-expanded={all} onclick={() => (all = !all)}>
              {all ? 'Show fewer months' : `Show all ${months.length} months`}
            </Button>
          </div>
        {/if}
      {/if}
    </GlassCard>
  </div>
{/if}

<style>
  .head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 8px;
  }
  h3 {
    margin: 0;
    font-size: var(--fs-md);
    font-weight: 650;
  }
  .sub,
  dt {
    font-size: var(--fs-xs);
    color: var(--text-muted);
  }
  .figures {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px 36px;
  }
  .now {
    margin: 0;
    font-size: var(--fs-2xl);
    font-weight: 700;
    letter-spacing: -0.02em;
  }
  dl {
    display: flex;
    flex-wrap: wrap;
    gap: 10px 28px;
    margin: 0;
  }
  dd {
    margin: 0;
  }
  .tn {
    font-variant-numeric: tabular-nums;
  }
  table {
    width: 100%;
    margin-top: 14px;
    border-collapse: collapse;
    font-size: var(--fs-sm);
  }
  th,
  td {
    padding: 6px 0 6px 12px;
    text-align: right;
    white-space: nowrap;
  }
  th:first-child {
    padding-left: 0;
    text-align: left;
  }
  thead th {
    font-size: var(--fs-xs);
    font-weight: 600;
    color: var(--text-muted);
  }
  tbody th {
    font-weight: 500;
  }
  tbody tr {
    border-top: 1px solid var(--divider);
  }
  td:last-child {
    font-weight: 650;
  }
  .more {
    margin-top: 6px;
  }
  @media (max-width: 560px) {
    /* the change says it */
    :is(th, td):is(:nth-child(2), :nth-child(3)) {
      display: none;
    }
  }
</style>
