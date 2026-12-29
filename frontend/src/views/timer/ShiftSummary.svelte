<script lang="ts">
  import { t } from '../../lib/i18n';
  import { settings } from '../../lib/stores/settings';
  import { elapsedSeconds, liveSupplement, timer } from '../../lib/stores/timer';
  import { supplementSince } from '../../lib/supplements';
  import { formatDuration, formatMoney, formatRate, fromIsoDateTime, hhmm, strftime } from '../../lib/time';

  /** Started / elapsed / earned strip for stop and close confirms. Ticks live
   *  when `startIso` is the running shift, else uses `elapsedMinutes`. */
  let {
    startIso,
    elapsedMinutes = 0,
    job = '',
    tone = 'accent',
  }: { startIso: string; elapsedMinutes?: number; job?: string; tone?: 'accent' | 'warning' | 'danger' } = $props();

  const start = $derived(fromIsoDateTime(startIso));
  const live = $derived($timer.running && $timer.start_iso === startIso);
  const minutes = $derived(live ? Math.floor($elapsedSeconds / 60) : elapsedMinutes);
  const rate = $derived($timer.pay_rate || 0);
  const extra = $derived.by(() => {
    if (live) return $liveSupplement;
    const from = start?.getTime();
    return from === undefined ? 0 : supplementSince($settings.supplements, rate, from, from + minutes * 60_000, minutes * 60);
  });
  const earned = $derived((minutes / 60) * rate + extra);
  const sameDay = $derived(start ? start.toDateString() === new Date().toDateString() : true);
</script>

<div class="summary tone-{tone}">
  <div class="cell">
    <span class="k">{t('Started')}</span>
    <span class="v num">{start ? hhmm(start) : '—'}</span>
    <span class="s">{start ? (sameDay ? t('today') : strftime(start, '%a %d %b')) : ''}</span>
  </div>
  <div class="cell">
    <span class="k">{t('Elapsed')}</span>
    <span class="v num">{formatDuration(minutes)}</span>
    <span class="s">{job || ' '}</span>
  </div>
  <div class="cell">
    <span class="k">{t('Earned')}</span>
    <span class="v num">{formatMoney(earned)}</span>
    <span class="s wrap">@ {formatRate(rate)}{extra >= 0.005 ? ` +\u00a0${formatMoney(extra)}` : ''}</span>
  </div>
</div>

<style>
  .summary {
    --tone: var(--accent);
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 1px;
    border-radius: var(--radius-md);
    overflow: hidden;
    border: 1px solid color-mix(in srgb, var(--tone) 28%, var(--glass-border));
    background: color-mix(in srgb, var(--tone) 22%, var(--glass-border));
    margin-bottom: 14px;
  }
  /* '10 h 30 min' needs more room than '10h 30m' */
  :global(html[lang='fi']) .summary {
    grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.3fr) minmax(0, 1fr);
  }
  .tone-warning {
    --tone: var(--amber);
  }
  .tone-danger {
    --tone: var(--danger);
  }
  .cell {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 10px 12px;
    background: color-mix(in srgb, var(--tone) 7%, var(--glass-solid));
    min-width: 0;
  }
  .k {
    font-size: var(--fs-xs);
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--text-subtle);
  }
  .v {
    font-size: var(--fs-lg);
    font-weight: 650;
    color: var(--text);
  }
  .s {
    font-size: var(--fs-xs);
    color: var(--text-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  /* A supplement goes on a second line rather than being cut off. */
  .wrap {
    white-space: normal;
  }
</style>
