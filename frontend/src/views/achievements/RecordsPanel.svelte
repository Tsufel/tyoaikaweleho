<script lang="ts">
  // Hall of fame: personal records from get_records (records.py), at the top of
  // the Achievements sheet and as a card on Stats. Re-asked whenever
  // achievements are (same triggers); a failed load just leaves the panel out,
  // records never block anything.
  import { api } from '../../lib/api/bridge';
  import type { RecordsData } from '../../lib/api/types';
  import { t } from '../../lib/i18n';
  import { fly } from '../../lib/motion';
  import { achievements } from '../../lib/stores/achievements';
  import GlassCard from '../../lib/ui/GlassCard.svelte';
  import { recordTiles } from './records';

  /** `card`: Stats' card, which isn't there before the first shift. */
  let { card = false }: { card?: boolean } = $props();

  let data = $state<RecordsData | null>(null);
  let seq = 0;

  async function load() {
    const mine = ++seq;
    try {
      const r = await api.get_records();
      if (mine === seq && r?.ok) data = r;
    } catch {
      // keep what we had
    }
  }

  $effect(() => {
    void $achievements; // re-read with every achievements check
    void load();
  });

  const tiles = $derived(data ? recordTiles(data) : []);
</script>

{#snippet list()}
  <dl>
    {#each tiles as tile (tile.label)}
      <div class="tile">
        <dt>{tile.label}</dt>
        <dd class="v">{tile.value}</dd>
        {#if tile.sub}<dd class="sub">{tile.sub}</dd>{/if}
      </div>
    {/each}
  </dl>
{/snippet}

{#if card}
  {#if data?.total_shifts && tiles.length}
    <div in:fly={{ y: 16 }}>
      <GlassCard tag="section" padding="18px 20px" aria-labelledby="stats-records">
        <div class="head">
          <h3 id="stats-records">{t('Records and streaks')}</h3>
          <span class="sub">{t('All time')}</span>
        </div>
        {@render list()}
      </GlassCard>
    </div>
  {/if}
{:else if data}
  <section class="records" aria-labelledby="ach-records">
    <h3 id="ach-records">{t('Hall of fame')}</h3>
    {#if data.total_shifts === 0}
      <p class="empty">{t('Your records show up here after your first shift.')}</p>
    {:else}
      {@render list()}
    {/if}
  </section>
{/if}

<style>
  .records {
    padding: 12px;
    border-radius: var(--radius-md);
    border: 1px solid color-mix(in srgb, var(--violet) 30%, transparent);
    background: color-mix(in srgb, var(--violet) 7%, transparent);
  }
  .head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 12px;
  }
  .head h3 {
    margin: 0;
    font-size: var(--fs-md);
    font-weight: 650;
  }
  .records h3 {
    margin: 0 0 8px;
    font-size: var(--fs-sm);
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: color-mix(in srgb, var(--violet) 70%, var(--text));
  }
  dl {
    margin: 0;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 10px 14px;
  }
  .tile {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  dt,
  .sub,
  .empty {
    font-size: var(--fs-xs);
    color: var(--text-muted);
  }
  dd {
    margin: 0;
  }
  .v {
    font-weight: 700;
    font-size: var(--fs-lg);
    font-variant-numeric: tabular-nums;
  }
  .sub {
    overflow-wrap: anywhere; /* a week with its date is long in Finnish */
  }
  .empty {
    margin: 0;
  }
</style>
