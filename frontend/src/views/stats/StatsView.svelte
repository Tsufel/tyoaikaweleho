<script lang="ts" module>
  import type { Granularity } from '../../lib/api/types';
  import type { DateRange, Preset } from './ranges';

  // Remembered while the app runs (the view is remounted on every visit).
  const memory: {
    preset: Preset;
    offset: number;
    /** The day `offset` counts from. */
    since: string;
    granularity: Granularity | null;
    custom: DateRange | null;
    jobMetric: 'hours' | 'shifts';
  } = {
    preset: 'month',
    offset: 0,
    since: '',
    granularity: null,
    custom: null,
    jobMetric: 'hours',
  };
</script>

<script lang="ts">
  import { onDestroy, onMount, untrack } from 'svelte';
  import { get } from 'svelte/store';
  import { api, onEvent } from '../../lib/api';
  import type { StatsBucket, StatsData, StatsSpan } from '../../lib/api/types';
  import { navigate, section, settings, shifts, todayIso } from '../../lib/stores/app';
  import { setViewMonth, showEntry } from '../../lib/stores/entries';
  import { achievements, medalUrl, openAchievements, unlockedCount } from '../../lib/stores/achievements';
  import { timer } from '../../lib/stores/timer';
  import { medalImg } from '../../lib/medalImage';
  import { fade, fly, stagger } from '../../lib/motion';
  import { dayMonth, formatDuration, formatHours, formatMoney, formatRate, fromIsoDate } from '../../lib/time';
  import { finnish, t, tn } from '../../lib/i18n';
  import Rich from '../../lib/i18n/Rich.svelte';
  import { Button, CalendarPopover, GlassCard, Icon, Segmented, Spinner, tooltip } from '../../lib/ui';
  import AreaChart from '../../charts/AreaChart.svelte';
  import BarChart from '../../charts/BarChart.svelte';
  import DonutChart from '../../charts/DonutChart.svelte';
  import {
    bucketTargets,
    cumulative,
    earningsModel,
    kpiDelta,
    earningsChange,
    previousTotalsAt,
    shiftSlices,
    type DailyEarnings,
    type KpiDelta,
  } from '../../charts/chartUtils';
  import RecordsPanel from '../achievements/RecordsPanel.svelte';
  import BalanceCard from './BalanceCard.svelte';
  import KpiTile from './KpiTile.svelte';
  import {
    GRANULARITIES,
    PRESETS,
    allTimeRange,
    defaultGranularity,
    fitGranularity,
    formatRange,
    granularityAllowed,
    keepOffset,
    periodTitle,
    presetRange,
    previousPeriod,
    shiftRange,
    shortDate,
    validateRange,
    type PreviousPeriod,
  } from './ranges';

  let preset = $state<Preset>(memory.preset);
  /** Follows the day, like everything here that is "this" week or month: the
   *  page may stay open in the tray for weeks. */
  const today = $derived(fromIsoDate($todayIso)!);
  /** Periods from the current one, as picked on a day. */
  let picked = $state({ offset: memory.offset, since: memory.since || $todayIso });
  const offset = $derived(keepOffset(preset, picked.offset, fromIsoDate(picked.since)!, today));
  const goTo = (off: number) => (picked = { offset: off, since: $todayIso });
  let custom = $state<DateRange>(memory.custom ?? presetRange('month', fromIsoDate($todayIso)!));
  /** First and last stored shift, for All time; null until fetched. */
  let span = $state<StatsSpan | null>(null);

  function rangeFor(p: Preset, off = 0): DateRange {
    if (p === 'custom') return custom;
    if (p === 'all') return allTimeRange(span ?? { first: null, last: null }, today);
    return presetRange(p, p === 'quarter' && off ? fromIsoDate(picked.since)! : today, off);
  }

  const range = $derived<DateRange>(rangeFor(preset, offset));
  const rangeError = $derived(preset === 'custom' ? validateRange(custom) : null);

  let granularity = $state<Granularity>(
    memory.granularity ?? defaultGranularity(memory.preset, untrack(() => rangeFor(memory.preset, offset))),
  );

  const granOptions = $derived(GRANULARITIES.filter((g) => granularityAllowed(g.value, range)));

  $effect(() => {
    const fit = fitGranularity(granularity, preset, range);
    if (fit !== granularity) granularity = fit;
  });

  $effect(() => {
    memory.preset = preset;
    memory.offset = picked.offset;
    memory.since = picked.since;
    memory.granularity = granularity;
    memory.custom = custom;
    memory.jobMetric = jobMetric;
  });

  function pickPreset(p: Preset) {
    if (p === 'custom') custom = { ...range };
    preset = p;
    goTo(0);
    granularity = defaultGranularity(p, rangeFor(p));
  }

  function stepPeriod(dir: -1 | 1) {
    if (preset === 'custom') custom = shiftRange(custom, dir);
    else if (preset !== 'all') goTo(offset + dir);
  }

  // ── data ───────────────────────────────────────────────────────
  let data = $state<StatsData | null>(null);
  /** The period before, for the earnings comparison; null when there is none or it failed. */
  let prev = $state<{ data: StatsData; period: PreviousPeriod } | null>(null);
  /** Day-level buckets of a running period grouped by week or month: "at this point" is then exact. */
  let daily = $state<DailyEarnings | null>(null);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let seq = 0;

  async function load() {
    if (rangeError || (preset === 'all' && !span)) return;
    const mySeq = ++seq;
    loading = true;
    const period = previousPeriod(preset, offset, range);
    const running = granularity !== 'day' && range.start <= $todayIso && $todayIso <= range.end;
    const none = Promise.resolve(null);
    const [r, pr, rd, prd] = await Promise.all([
      api.get_stats(range.start, range.end, granularity),
      period ? api.get_stats(period.range.start, period.range.end, granularity) : none,
      running ? api.get_stats(range.start, range.end, 'day') : none,
      running && period ? api.get_stats(period.range.start, period.range.end, 'day') : none,
    ]);
    if (mySeq !== seq) return;
    loading = false;
    if (r.ok && r.data) {
      data = r.data;
      prev = period && pr?.ok && pr.data ? { data: pr.data, period } : null;
      daily =
        rd?.ok && rd.data
          ? { current: rd.data.buckets, previous: prev && prd?.ok && prd.data ? prd.data.buckets : null }
          : null;
      error = null;
    } else {
      error = r.status === 'error' ? r.error.message : (r.message ?? t('Could not load stats.'));
    }
  }

  let spanSeq = 0;
  async function loadSpan() {
    const mySeq = ++spanSeq;
    const r = await api.get_stats_span();
    if (mySeq !== spanSeq) return;
    if (!r.ok) {
      if (preset === 'all') {
        loading = false;
        error = r.status === 'error' ? r.error.message : (r.message ?? t('Could not load stats.'));
      }
      return;
    }
    const first = r.first ?? null;
    const last = r.last ?? null;
    // a new object re-derives the range and refetches, so only on a change
    if (span?.first !== first || span?.last !== last) span = { first, last };
  }

  const ratesKey = $derived(JSON.stringify($settings.pay_rates));

  function refresh() {
    void loadSpan();
    void load();
  }

  $effect(() => {
    void range.start;
    void range.end;
    void $todayIso; // "at this point" of the comparisons
    void granularity;
    void ratesKey;
    void load();
  });

  const offs: (() => void)[] = [];
  onMount(() => {
    void loadSpan();
    offs.push(onEvent('data:changed', refresh));
    offs.push(onEvent('timer:changed', refresh));
    let wasRunning = get(timer).running;
    offs.push(
      timer.subscribe((s) => {
        if (wasRunning && !s.running) refresh();
        wasRunning = s.running;
      }),
    );
  });
  onDestroy(() => offs.forEach((f) => f()));

  // ── derived view model ─────────────────────────────────────────
  const targetHours = $derived($settings.ui_prefs.target_hours);
  const targets = $derived(data ? bucketTargets(data.buckets, data.granularity, data.start, data.end, targetHours) : []);
  const achTotal = $derived($achievements?.items.length || 28);
  // all-time, newest first: the tile ignores the picked range
  const latestAch = $derived(
    ($achievements?.items ?? [])
      .filter((a) => a.met_on)
      .sort((a, b) => (a.met_on! < b.met_on! ? 1 : a.met_on! > b.met_on! ? -1 : 0))
      .slice(0, 3),
  );
  const empty = $derived(!!data && data.totals.shifts === 0);
  const unit = $derived(data?.granularity ?? granularity);
  const hoursPerUnit = $derived(t(unit === 'day' ? 'Hours per day' : unit === 'week' ? 'Hours per week' : 'Hours per month'));
  const metTarget = $derived(
    data ? data.buckets.filter((b, i) => targets[i] > 0 && b.minutes / 60 >= targets[i]).length : 0,
  );
  // Days: out of the days worked (weekends have no target of their own); weeks/months: those with weekdays.
  const targetBuckets = $derived(
    !data ? 0 : unit === 'day' ? data.buckets.filter((b) => b.minutes > 0).length : targets.filter((h) => h > 0).length,
  );

  let showTable = $state(false);
  let jobMetric = $state<'hours' | 'shifts'>(memory.jobMetric);
  const slices = $derived(data ? shiftSlices(data.by_shift, $shifts, jobMetric) : []);
  const JOB_METRICS: { value: 'hours' | 'shifts'; label: string }[] = [
    { value: 'hours', label: t('Hours') },
    { value: 'shifts', label: t('Shifts') },
  ];

  // ── earnings running total ─────────────────────────────────────
  /** Day-level buckets of both periods: the chart's own when it groups by day. */
  const dayLevel = $derived<DailyEarnings | null>(
    data?.granularity === 'day' ? { current: data.buckets, previous: prev?.data.buckets ?? null } : daily,
  );
  const earn = $derived(
    data ? earningsModel(
          data.buckets,
          data.start,
          data.end,
          $todayIso,
          prev?.data.buckets ?? null,
          span?.first ?? null,
          dayLevel,
        )
      : null,
  );
  /** The chart only has room for the pace line when today is not in the last bucket. */
  const paceDrawn = $derived(!!data && !!earn && earn.projected !== null && earn.elapsed < data.buckets.length - 1);
  const earnCompare = $derived.by(() => {
    if (!data || !earn || earn.previousAt === null || !prev) return null;
    const diff = Math.round((earn.now - earn.previousAt) * 100) / 100;
    const who = prev.period.phrase;
    if (diff === 0) return { tone: 'even', amount: '', text: t(earn.over ? 'Level with {who}' : 'Level with {who} at this point', { who }) };
    const text = earn.over
      ? t(diff > 0 ? 'more than {who}' : 'less than {who}', { who })
      : t(diff > 0 ? 'ahead of {who} at this point' : 'behind {who} at this point', { who });
    return { tone: diff > 0 ? 'up' : 'down', amount: formatMoney(Math.abs(diff)), text };
  });
  const runningTotals = $derived(data ? cumulative(data.buckets.map((b) => b.earnings)) : []);

  const oneRate = $derived($settings.pay_rates.length <= 1);
  const extras = $derived($settings.supplements.length > 0);
  const rateNote = $derived.by(() => {
    if (!data) return '';
    if (oneRate) {
      return t(
        extras ? 'Earnings use your pay rate, {rate}, and your supplements.' : 'Earnings use your pay rate, {rate}.',
        { rate: formatRate(data.pay_rate) },
      );
    }
    return t(
      extras
        ? 'Each shift earns the pay rate of its own date, and your supplements.'
        : 'Each shift earns the pay rate of its own date.',
    );
  });
  /** The rate of the shifts shown, when they all have the same one. */
  const shownRate = $derived(data?.longest?.entry.rate ?? data?.pay_rate ?? 0);
  const rateSub = $derived.by(() => {
    if (data?.mixed_rates) return t(extras ? 'at each shift’s own rate + supplements' : 'at each shift’s own rate');
    return t(extras ? 'at {rate} + supplements' : 'at {rate}', { rate: formatRate(shownRate) });
  });

  // ── change from the previous period, at the same point ─────────
  const deltas = $derived.by((): Record<'minutes' | 'earnings' | 'avg' | 'days', KpiDelta | null> | null => {
    // nothing to compare against before the first shift of the period before
    if (!data || !prev || prev.data.totals.shifts === 0) return null;
    const before = previousTotalsAt(data.start, data.end, $todayIso, dayLevel, prev.data.totals);
    if (!before) return null;
    const who = prev.period.phrase;
    const when = $todayIso > data.end ? '' : ` ${t('at this point')}`;
    const now = data.totals;
    const earnDiff = earningsChange(now, before, oneRate && !extras ? data.pay_rate : null);
    // from whole minutes, not from averages the backend rounded: the same hours read "Same"
    const avgDiff =
      now.worked_days > 0 && before.worked_days > 0
        ? Math.round(now.minutes / now.worked_days - before.minutes / before.worked_days)
        : null;
    return {
      minutes: kpiDelta(now.minutes, before.minutes, formatDuration, who, when),
      earnings: kpiDelta(earnDiff, 0, formatMoney, who, when),
      avg: avgDiff !== null ? kpiDelta(avgDiff, 0, formatDuration, who, when) : null,
      days: kpiDelta(now.worked_days, before.worked_days, (n) => tn(n, '1 day', '{n} days'), who, when),
    };
  });

  // ── pickers ────────────────────────────────────────────────────
  let startBtn = $state<HTMLButtonElement>();
  let endBtn = $state<HTMLButtonElement>();
  let picking = $state<'start' | 'end' | null>(null);

  const dateText = (iso: string) => {
    const d = fromIsoDate(iso);
    if (d && finnish) return dayMonth(d, true);
    return d ? d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : iso;
  };

  // ── drill-down ─────────────────────────────────────────────────
  async function openBucket(b: StatsBucket) {
    const d = fromIsoDate(b.start);
    if (!d || !(await navigate('main'))) return;
    section.set('shifts');
    await setViewMonth(d.getFullYear(), d.getMonth() + 1);
  }

  async function openLongest() {
    const l = data?.longest;
    if (!l || !(await navigate('main'))) return;
    section.set('shifts');
    await showEntry(l.entry);
  }

  const shiftsWord = (n: number) => tn(n, '1 shift', '{n} shifts');
</script>

<div class="stats">
  <header class="bar glass" in:fly={{ y: -8 }}>
    <div class="title">
      <h2>{periodTitle(preset, offset, range)}</h2>
      <p class="range num">{formatRange(range)}</p>
    </div>

    <div class="nav">
      <button
        type="button"
        class="chev lg-gel"
        aria-label={t('Previous period')}
        use:tooltip={t('Previous period')}
        disabled={!!rangeError || preset === 'all'}
        onclick={() => stepPeriod(-1)}
      >
        <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
      </button>
      <Button
        variant="ghost"
        size="sm"
        disabled={preset !== 'custom' && offset === 0}
        tooltip={t('Back to the current period')}
        onclick={() => (preset === 'custom' ? pickPreset('month') : goTo(0))}
      >
        {t('Now')}
      </Button>
      <button
        type="button"
        class="chev lg-gel"
        aria-label={t('Next period')}
        use:tooltip={t('Next period')}
        disabled={!!rangeError || preset === 'all'}
        onclick={() => stepPeriod(1)}
      >
        <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
      </button>
    </div>

    <div class="controls">
      <Segmented value={preset} options={PRESETS} label={t('Range')} size="sm" onchange={pickPreset} />
      <Segmented bind:value={granularity} options={granOptions} label={t('Group by')} size="sm" />
    </div>

    {#if preset === 'custom'}
      <div class="custom" transition:fly={{ y: -6 }}>
        <span class="lbl" id="stats-from">{t('From')}</span>
        <button
          bind:this={startBtn}
          type="button"
          class="date-btn num"
          aria-labelledby="stats-from stats-from-v"
          aria-haspopup="dialog"
          aria-expanded={picking === 'start'}
          onclick={() => (picking = picking === 'start' ? null : 'start')}
        >
          <Icon name="calendar" size={15} /><span id="stats-from-v">{dateText(custom.start)}</span>
        </button>
        <span class="lbl" id="stats-to">{t('to##date')}</span>
        <button
          bind:this={endBtn}
          type="button"
          class="date-btn num"
          aria-labelledby="stats-to stats-to-v"
          aria-haspopup="dialog"
          aria-expanded={picking === 'end'}
          onclick={() => (picking = picking === 'end' ? null : 'end')}
        >
          <Icon name="calendar" size={15} /><span id="stats-to-v">{dateText(custom.end)}</span>
        </button>
        {#if rangeError}<span class="err" role="alert">{rangeError}</span>{/if}
      </div>
    {/if}
  </header>

  {#if error && !data}
    <GlassCard class="state" tag="section">
      <Icon name="error" size={28} />
      <p>{error}</p>
      <Button variant="primary" icon="refresh" onclick={refresh}>{t('Try again')}</Button>
    </GlassCard>
  {:else if !data}
    <div class="kpis" aria-hidden="true">
      {#each Array(6) as _, i (i)}<div class="tile-skel glass"></div>{/each}
    </div>
    <div class="center"><Spinner size={28} label={t('Loading stats')} /></div>
  {:else}
    <p class="note" in:fade>
      <Icon name="info" size={14} />
      <span>
        {rateNote}
        {#if data.open_entries > 0}
          {tn(
            data.open_entries,
            '1 shift without an end time is left out.',
            '{n} shifts without an end time are left out.',
          )}
        {/if}
      </span>
      {#if loading}<Spinner size={14} label={t('Updating')} />{/if}
      {#if error}<span class="err" role="alert">{error}</span>{/if}
    </p>

    <section class="kpis" aria-label={t('Summary')} class:busy={loading}>
      <div in:fly={{ y: 14, delay: stagger(0, 50) }}>
        <KpiTile
          icon="clock"
          label={t('Total hours')}
          value={data.totals.minutes}
          format={formatDuration}
          tone="violet"
          delta={deltas?.minutes}
        >
          {#snippet sub()}{shiftsWord(data!.totals.shifts)}{/snippet}
        </KpiTile>
      </div>
      <div in:fly={{ y: 14, delay: stagger(1, 50) }}>
        <KpiTile
          icon="euro"
          label={t('Earnings')}
          value={data.totals.earnings}
          format={formatMoney}
          tone="cyan"
          delay={60}
          delta={deltas?.earnings}
        >
          {#snippet sub()}{rateSub}{/snippet}
        </KpiTile>
      </div>
      <div in:fly={{ y: 14, delay: stagger(2, 50) }}>
        <KpiTile
          icon="chart"
          label={t('Avg per worked day')}
          value={data.avg_per_worked_day.minutes}
          format={formatDuration}
          tone="magenta"
          delay={120}
          delta={deltas?.avg}
        >
          {#snippet sub()}{t('{money} per day', { money: formatMoney(data!.avg_per_worked_day.earnings) })}{/snippet}
        </KpiTile>
      </div>
      <div in:fly={{ y: 14, delay: stagger(3, 50) }}>
        <KpiTile
          icon="flame"
          label={t('Longest shift')}
          value={data.longest?.minutes ?? 0}
          format={formatDuration}
          tone="amber"
          delay={180}
        >
          {#snippet sub()}
            {#if data!.longest}
              <button type="button" class="link" onclick={openLongest}>
                {data!.longest.entry.display_date}{data!.longest.entry.job_shift ? ` · ${data!.longest.entry.job_shift}` : ''}
              </button>
            {:else}—{/if}
          {/snippet}
        </KpiTile>
      </div>
      <div in:fly={{ y: 14, delay: stagger(4, 50) }}>
        <KpiTile
          icon="calendar"
          label={t('Days worked')}
          value={data.totals.worked_days}
          format={(n) => String(Math.round(n))}
          tone="teal"
          delay={240}
          delta={deltas?.days}
        >
          {#snippet sub()}
            {#if targetBuckets > 0 && !empty}
              {t(
                unit === 'day'
                  ? '{met} of {n} worked days at target'
                  : unit === 'week'
                    ? '{met} of {n} weeks at target'
                    : '{met} of {n} months at target',
                { met: metTarget, n: targetBuckets },
              )}
            {:else}
              {t(data!.totals.worked_days === 1 ? 'day with hours' : 'days with hours')}
            {/if}
          {/snippet}
        </KpiTile>
      </div>
      <div in:fly={{ y: 14, delay: stagger(5, 50) }}>
        <KpiTile
          icon="trophy"
          label={t('Achievements')}
          value={unlockedCount($achievements)}
          format={(n) => `${Math.round(n)} / ${achTotal}`}
          tone="amber"
          delay={300}
        >
          {#snippet sub()}
            <span class="ach">
              {#each latestAch as a (a.id)}<img use:medalImg={medalUrl(a)} alt={a.title} title={a.title} />{/each}
              <button type="button" class="link" onclick={() => void openAchievements()}>
                {t(latestAch.length ? 'View all' : 'See what to unlock')}
              </button>
            </span>
          {/snippet}
        </KpiTile>
      </div>
    </section>

    {#if empty}
      <div in:fly={{ y: 16, delay: stagger(5, 50) }}>
        <GlassCard class="state empty" tag="section" aria-labelledby="stats-empty">
          <span class="empty-orb" aria-hidden="true"><Icon name="chart" size={30} /></span>
          <h3 id="stats-empty">{t('No shifts in this period')}</h3>
          <p>
            {t('Shifts you clock with the timer or add by hand show up here.')}
            {t(preset === 'all' ? 'Press START on the timer or add a shift.' : 'Try another range, or All time for every shift.')}
          </p>
          <div class="empty-actions">
            {#if preset !== 'all'}
              <Button variant="primary" icon="chart" onclick={() => pickPreset('all')}>{t('Show all time')}</Button>
            {/if}
            <Button variant="secondary" icon="timer" onclick={() => void navigate('main')}>{t('Go to timer')}</Button>
          </div>
        </GlassCard>
      </div>
    {:else}
      <div class="charts" class:busy={loading}>
        <div class="span-2" in:fly={{ y: 16, delay: stagger(5, 50) }}>
          <GlassCard tag="section" padding="18px 20px 14px" aria-labelledby="stats-hours">
            <div class="card-head">
              <h3 id="stats-hours">{hoursPerUnit}</h3>
              <span class="legend-inline">
                <span class="key bar-key" aria-hidden="true"></span>{t('Hours')}
                {#if targetBuckets > 0}<span class="key target-key" aria-hidden="true"></span>{t('Target ({hours}/day)', { hours: formatHours(targetHours) })}{/if}
              </span>
              <Button
                variant="ghost"
                size="sm"
                icon={showTable ? 'chart' : 'list'}
                aria-pressed={showTable}
                onclick={() => (showTable = !showTable)}
              >
                {t(showTable ? 'Chart' : 'Table')}
              </Button>
            </div>
            {#if showTable}
              <div class="table-wrap" in:fade>
                <table>
                  <thead>
                    <tr><th scope="col">{t(unit === 'day' ? 'Day' : unit === 'week' ? 'Week' : 'Month')}</th><th scope="col">{t('Hours')}</th><th scope="col">{t('Earnings')}</th><th scope="col">{t('Running total')}</th><th scope="col">{t('Shifts')}</th></tr>
                  </thead>
                  <tbody>
                    {#each data.buckets as b, i (b.key)}
                      <tr class:zero={b.minutes === 0}>
                        <th scope="row">{b.label}</th>
                        <td class="num">{formatDuration(b.minutes)}</td>
                        <td class="num">{formatMoney(b.earnings)}</td>
                        <td class="num">{formatMoney(runningTotals[i] ?? 0)}</td>
                        <td class="num">{b.shifts}</td>
                      </tr>
                    {/each}
                  </tbody>
                  <tfoot>
                    <tr>
                      <th scope="row">{t('Total')}</th>
                      <td class="num">{formatDuration(data.totals.minutes)}</td>
                      <td class="num">{formatMoney(data.totals.earnings)}</td>
                      <td class="num">{formatMoney(data.totals.earnings)}</td>
                      <td class="num">{data.totals.shifts}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            {:else}
              <BarChart
                buckets={data.buckets}
                {targets}
                label="{hoursPerUnit}, {formatRange(range)}"
                granularity={data.granularity}
                onopen={openBucket}
              />
            {/if}
          </GlassCard>
        </div>

        <div in:fly={{ y: 16, delay: stagger(6, 50) }}>
          <GlassCard tag="section" padding="18px 20px 14px" aria-labelledby="stats-earn">
            <div class="card-head">
              <h3 id="stats-earn">{t('Earnings, running total')}</h3>
              <span class="big num">{formatMoney(data.totals.earnings)}</span>
            </div>
            {#if earn && (earnCompare || earn.projected !== null)}
              <p class="earn-meta">
                {#if earnCompare}
                  <span class="cmp {earnCompare.tone}">
                    {#if earnCompare.amount}
                      <Icon name={earnCompare.tone === 'up' ? 'chevron-up' : 'chevron-down'} size={13} />
                      <b class="num">{earnCompare.amount}</b>
                    {/if}
                    {earnCompare.text}
                  </span>
                {/if}
                {#if earn.projected !== null}
                  <span class="pace-note">
                    <Rich text={t('On pace for {money} by {date}')} date={shortDate(data.end)}>
                      {#snippet money()}<b class="num">{formatMoney(earn!.projected!)}</b>{/snippet}
                    </Rich>
                  </span>
                {/if}
              </p>
            {/if}
            {#if earn}
              <span class="legend-inline earn-legend" aria-hidden="true">
                <span class="key line-key"></span>{t('Earned')}
                {#if paceDrawn}<span class="key pace-key"></span>{t('Pace')}{/if}
                {#if earn.previous && prev && data.buckets.length > 1}<span class="key prev-key"></span>{prev.period.name}{/if}
              </span>
              <AreaChart
                buckets={data.buckets}
                model={earn}
                previousName={prev?.period.name}
                granularity={data.granularity}
                label={t('Running total of earnings, {range}', { range: formatRange(range) })}
              />
            {/if}
          </GlassCard>
        </div>

        <div in:fly={{ y: 16, delay: stagger(7, 50) }}>
          <GlassCard tag="section" padding="18px 20px" aria-labelledby="stats-jobs">
            <div class="card-head">
              <h3 id="stats-jobs">{t('By job / shift')}</h3>
              <Segmented bind:value={jobMetric} options={JOB_METRICS} label={t('Measure jobs by')} size="sm" />
            </div>
            <DonutChart
              {slices}
              metric={jobMetric}
              label={t(jobMetric === 'shifts' ? 'Shifts by job or shift' : 'Hours by job or shift')}
            />
          </GlassCard>
        </div>
      </div>
    {/if}
    <!-- all time, whatever the range -->
    <BalanceCard />
    <RecordsPanel card />
  {/if}
</div>

{#if picking === 'start'}
  <CalendarPopover
    anchor={startBtn}
    value={custom.start}
    onpick={(iso) => (custom = { ...custom, start: iso })}
    onclose={() => (picking = null)}
  />
{:else if picking === 'end'}
  <CalendarPopover
    anchor={endBtn}
    value={custom.end}
    onpick={(iso) => (custom = { ...custom, end: iso })}
    onclose={() => (picking = null)}
  />
{/if}

<style>
  .stats {
    /* categorical slots — validated (dataviz validator) on #18173a / #fbfaff */
    --series-1: #8b6cff;
    --series-2: #0aa3bb;
    --series-3: #e0559a;
    --series-4: #c4880c;
    --series-5: #139c86;
    --series-other: #6d6b93;
    --chart-bar-a: #5b3ef0;
    --chart-bar-b: #a78bfa;
    --chart-bar-hot: #22d3ee;
    --chart-target: #fbbf24;
    --chart-target-text: var(--warning-text);
    --chart-area: #22d3ee;
    --chart-line-a: #8b6cff;
    --chart-line-b: #22d3ee;
    --chart-glow: rgba(124, 92, 255, 0.55);
    --chart-glow-2: rgba(34, 211, 238, 0.45);

    display: flex;
    flex-direction: column;
    gap: 16px;
    padding-bottom: 24px;
    min-width: 0;
  }
  :global(:root[data-theme='light']) .stats {
    --series-1: #6847f5;
    --series-2: #0e8aa5;
    --series-3: #d1437f;
    --series-4: #b97806;
    --series-5: #0f8a73;
    --series-other: #a3a0c2;
    --chart-bar-a: #6847f5;
    --chart-bar-b: #a78bfa;
    --chart-bar-hot: #0e8aa5;
    --chart-target: #c2690a;
    --chart-area: #0e8aa5;
    --chart-line-a: #6847f5;
    --chart-line-b: #0e8aa5;
    --chart-glow: rgba(104, 71, 245, 0.35);
    --chart-glow-2: rgba(14, 138, 165, 0.3);
  }

  .bar {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas:
      'title nav'
      'controls controls'
      'custom custom';
    align-items: center;
    gap: 12px 16px;
    padding: 16px 20px;
    border-radius: var(--radius-xl);
  }
  @media (min-width: 1100px) {
    .bar {
      grid-template-columns: minmax(0, 1fr) auto auto;
      grid-template-areas:
        'title controls nav'
        'custom custom custom';
    }
  }
  /* the longer Finnish choices leave the title no room on one row */
  @media (min-width: 1100px) and (max-width: 1279.98px) {
    :global(:root[lang='fi']) .bar {
      grid-template-columns: minmax(0, 1fr) auto;
      grid-template-areas:
        'title nav'
        'controls controls'
        'custom custom';
    }
  }
  .title {
    grid-area: title;
    min-width: 0;
  }
  h2 {
    margin: 0;
    font-size: var(--fs-xl);
    font-weight: 750;
    letter-spacing: -0.02em;
  }
  .range {
    margin: 2px 0 0;
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }
  .nav {
    grid-area: nav;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .chev {
    display: grid;
    place-items: center;
    width: 32px;
    height: 32px;
    border: 1px solid var(--glass-border);
    border-radius: 50%;
    background: var(--neutral-fill);
    color: var(--text);
    cursor: pointer;
    transition:
      background var(--dur-fast),
      transform var(--dur-fast),
      box-shadow var(--dur-med);
  }
  .chev svg {
    fill: none;
    stroke: currentColor;
    stroke-width: 2.4;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .chev:hover:not(:disabled) {
    background: var(--neutral-fill-hover);
    box-shadow: 0 0 18px -4px var(--accent-glow);
  }
  .chev:active:not(:disabled) {
    transform: scale(0.94);
  }
  .chev:disabled {
    opacity: 0.4;
    cursor: default;
  }
  .chev:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }
  .controls {
    grid-area: controls;
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
  }
  .custom {
    grid-area: custom;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .lbl {
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }
  .date-btn {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    height: 32px;
    padding: 0 12px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--field-border);
    background: var(--field-bg);
    color: var(--text);
    font-size: var(--fs-sm);
    cursor: pointer;
    transition:
      background var(--dur-fast),
      transform var(--dur-fast);
  }
  .date-btn:hover {
    background: var(--field-bg-focus);
  }
  .date-btn:active {
    transform: scale(0.97);
  }
  .date-btn:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }
  .err {
    color: var(--danger-text);
    font-size: var(--fs-sm);
    font-weight: 600;
  }

  .note {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    margin: -4px 4px 0;
    color: var(--text-muted);
    font-size: var(--fs-xs);
  }

  /* 6 tiles: 3×2, one row when wide, 2×3 when narrow (never a lone orphan) */
  .kpis {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 12px;
    transition: opacity var(--dur-med);
  }
  @media (min-width: 1280px) {
    .kpis {
      grid-template-columns: repeat(6, minmax(0, 1fr));
    }
  }
  @media (max-width: 600px) {
    .kpis {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }
  .kpis > div {
    min-width: 0;
    display: flex;
  }
  .kpis > div > :global(*) {
    flex: 1;
  }
  .tile-skel {
    height: 112px;
    border-radius: var(--radius-lg);
    opacity: 0.6;
  }
  .busy {
    opacity: 0.72;
  }
  .center {
    display: grid;
    place-items: center;
    padding: 48px 0;
  }

  .charts {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 14px;
    transition: opacity var(--dur-med);
  }
  .span-2 {
    grid-column: 1 / -1;
  }
  @media (max-width: 860px) {
    .charts {
      grid-template-columns: minmax(0, 1fr);
    }
  }
  .card-head {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 10px;
    flex-wrap: wrap;
  }
  .card-head h3 {
    margin: 0;
    font-size: var(--fs-md);
    font-weight: 650;
    margin-right: auto;
  }
  .big {
    font-size: var(--fs-lg);
    font-weight: 700;
  }
  .legend-inline {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    color: var(--text-muted);
    font-size: var(--fs-xs);
  }
  .key {
    display: inline-block;
    margin-left: 8px;
  }
  .bar-key {
    width: 10px;
    height: 10px;
    border-radius: 3px;
    background: linear-gradient(0deg, var(--chart-bar-a), var(--chart-bar-b));
  }
  .target-key {
    width: 16px;
    border-top: 2px dashed var(--chart-target);
  }
  .earn-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px 16px;
    margin: -4px 0 8px;
    font-size: var(--fs-sm);
    color: var(--text-muted);
  }
  .earn-meta b {
    color: var(--text);
    font-weight: 650;
  }
  .cmp {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .cmp.up,
  .cmp.up b {
    color: var(--success-text);
  }
  .cmp.down,
  .cmp.down b {
    color: var(--danger-text);
  }
  .earn-legend {
    display: flex;
    margin: 0 0 2px -8px;
  }
  .line-key {
    width: 16px;
    height: 3px;
    border-radius: 2px;
    background: linear-gradient(90deg, var(--chart-line-a), var(--chart-line-b));
  }
  .pace-key {
    width: 16px;
    border-top: 2px dashed var(--chart-line-b);
  }
  .prev-key {
    width: 16px;
    height: 2px;
    border-radius: 1px;
    background: var(--text-subtle);
    opacity: 0.7;
  }

  .table-wrap {
    max-height: 260px;
    overflow: auto;
    border-radius: var(--radius-md);
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--fs-sm);
  }
  th,
  td {
    padding: 6px 10px;
    text-align: right;
    border-bottom: 1px solid var(--divider);
  }
  th:first-child {
    text-align: left;
  }
  thead th {
    position: sticky;
    top: 0;
    background: var(--glass-solid);
    color: var(--text-muted);
    font-weight: 600;
  }
  tbody th {
    font-weight: 500;
  }
  tr.zero td {
    color: var(--text-subtle);
  }
  tfoot th,
  tfoot td {
    font-weight: 700;
    border-bottom: 0;
  }

  .link {
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent-text);
    font: inherit;
    cursor: pointer;
    text-decoration: underline;
    text-decoration-color: color-mix(in srgb, var(--accent-text) 40%, transparent);
    text-underline-offset: 2px;
    text-align: left;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .ach {
    display: flex;
    align-items: center;
    gap: 4px;
    min-width: 0;
  }
  .ach img {
    width: 22px;
    height: 22px;
    object-fit: contain;
  }
  .ach .link {
    margin-left: 4px;
  }
  .link:focus-visible {
    outline: 2px solid var(--focus-ring);
    border-radius: 4px;
  }

  .stats :global(.state) {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 12px;
    text-align: center;
    padding: 40px 24px;
  }
  .stats :global(.state h3) {
    margin: 4px 0 0;
    font-size: var(--fs-lg);
  }
  .stats :global(.state p) {
    margin: 0;
    max-width: 44ch;
    color: var(--text-muted);
  }
  .empty-actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 10px;
  }
  .empty-orb {
    display: grid;
    place-items: center;
    width: 72px;
    height: 72px;
    border-radius: 50%;
    color: var(--on-accent);
    background: radial-gradient(circle at 30% 30%, var(--chart-bar-b), var(--accent-strong) 60%, var(--accent-strong-2));
    box-shadow: 0 10px 40px -6px var(--accent-glow);
  }

  /* Liquid glass: clear chips (icon only) with gel press */
  :global(:root[data-glass='liquid']) .chev {
    background: linear-gradient(180deg, var(--lg-sheen), transparent 60%), var(--lg-clear);
    box-shadow: inset 0 1px 0 var(--glass-highlight);
  }
  :global(:root[data-glass='liquid']) .chev:hover:not(:disabled) {
    background: linear-gradient(180deg, var(--lg-sheen), transparent 60%), var(--neutral-fill-hover);
    box-shadow: inset 0 1px 0 var(--glass-highlight), 0 0 18px -4px var(--accent-glow);
  }
  :global(:root[data-glass='liquid']:not([data-motion='reduced'])) .chev.lg-gel {
    transition:
      background var(--dur-fast),
      transform var(--dur-fast),
      box-shadow var(--dur-med),
      scale 460ms var(--lg-spring);
  }
  :global(:root[data-glass='liquid']:not([data-motion='reduced'])) .chev.lg-gel:active:not(:disabled) {
    transform: none;
    scale: 1.06 0.94;
    transition-duration: var(--dur-fast), var(--dur-fast), var(--dur-med), 90ms;
  }
</style>
