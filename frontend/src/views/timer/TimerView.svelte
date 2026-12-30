<script lang="ts">
  import { onDestroy, tick, untrack } from 'svelte';
  import { onFx } from '../../fx/fire/fxBus';
  import { t } from '../../lib/i18n';
  import Rich from '../../lib/i18n/Rich.svelte';
  import { withCurrent } from '../../lib/jobShifts';
  import { fade, fly } from '../../lib/motion';
  import { lulz } from '../../lib/stores/motion';
  import { logChunkFailure } from '../../lib/lazyView';
  import { recentEntries } from '../../lib/stores/recentEntries';
  import { offerRecovery, pendingRecovery } from '../../lib/stores/recovery';
  import { settings, shifts } from '../../lib/stores/settings';
  import { elapsedSeconds, isPaused, liveEarnings, pausedSince, refreshTimer, timer } from '../../lib/stores/timer';
  import { formatClock, formatMoney, hhmm, noBreak, parseTimeInput, toIsoDate } from '../../lib/time';
  import { tooltip } from '../../lib/ui/actions';
  import { layoutPoint } from '../../lib/zoom';
  import Button from '../../lib/ui/Button.svelte';
  import Combobox from '../../lib/ui/Combobox.svelte';
  import Icon from '../../lib/ui/Icon.svelte';
  import Kbd from '../../lib/ui/Kbd.svelte';
  import Menu, { type MenuItem } from '../../lib/ui/Menu.svelte';
  import Popover from '../../lib/ui/Popover.svelte';
  import TextInput from '../../lib/ui/TextInput.svelte';
  import TimePicker from '../../lib/ui/TimePicker.svelte';
  import PetCompanion from '../pet/PetCompanion.svelte';
  import PetHint from '../pet/PetHint.svelte';
  import HeroRing from './HeroRing.svelte';
  import RollingText from './RollingText.svelte';
  import StartDial from './StartDial.svelte';
  import './setup';
  import {
    adjustShift,
    burst,
    busy,
    jobDraft,
    startDialShift,
    startShift,
    stillWorkingDismissed,
    stopShift,
    stopShiftAt,
    togglePause,
    wallClock,
  } from './timerActions';
  import {
    DIAL_RESET_MS,
    idleGreeting,
    agoText,
    clockGlyphs,
    dialDay,
    readDetailsOpen,
    writeDetailsOpen,
    earningsEquivalent,
    fireBadge,
    haloHue,
    pausedText,
    recentJobs,
    ringProgress,
    snapStart,
    spokenDuration,
    startedText,
    stillWorkingDue,
    stillWorkingText,
    targetText,
    weekMinutesSaved,
    weekText,
  } from './timerLogic';

  // The fire is an extra: if its chunk won't load, log it and carry on without.
  const loadFire = () =>
    import('../../fx/fire/FireLayer.svelte').catch((err) => {
      logChunkFailure('fire', err);
      return null;
    });

  let pickerBtn = $state<HTMLButtonElement>();
  let stage = $state<HTMLDivElement>();
  let cardEl = $state<HTMLElement>();
  let controlsEl = $state<HTMLDivElement>();
  let stopBtn = $state<HTMLButtonElement>();
  let pauseBtn = $state<HTMLButtonElement>();
  let pickerOpen = $state(false);
  let celebrate = $state(false);
  let celebrateTimer: ReturnType<typeof setTimeout> | undefined;

  const running = $derived($timer.running);
  const paused = $derived($isPaused);
  const target = $derived($settings.ui_prefs.target_hours || 8);
  // off the wall clock, so the day appears once midnight passes, paused or not
  const startedLabel = $derived(startedText($timer.start_iso, new Date($wallClock)));
  const pausedLabel = $derived($pausedSince === null ? '' : pausedText($pausedSince, new Date($wallClock)));
  /** Start picked on the idle dial (epoch ms), null = now. */
  let dialStart = $state<number | null>(null);
  let dialDragging = $state(false);
  /** When an untouched pick falls back to the live clock. */
  let dialResetAt = $state(0);
  /** Ring drawn rewound (ending at "now") from the first dial turn until the
   *  shift runs, so a reset drains it the way it came. */
  let dialRewind = $state(false);
  $effect(() => {
    if (running) {
      dialStart = null;
      dialDragging = false;
      dialRewind = false;
    } else if (dialStart != null) dialRewind = true;
  });
  // every change (or grab / release) of the dial, or a start attempt ending,
  // restarts the countdown
  $effect(() => {
    void dialStart;
    void dialDragging;
    void $busy;
    dialResetAt = Date.now() + DIAL_RESET_MS;
  });
  // keep a pick at the 23h55 limit valid as the clock ticks, so what's shown
  // is what gets saved
  $effect(() => {
    if (dialStart == null) return;
    const s = snapStart(dialStart, $wallClock);
    if (s !== dialStart) dialStart = s;
  });
  $effect(() => {
    if (dialStart != null && !dialDragging && !$busy && $wallClock >= dialResetAt) dialStart = null;
  });
  // day_off is today's: ask again once midnight passes
  const todayIso = $derived(toIsoDate(new Date($wallClock)));
  let dayOffAsOf = untrack(() => todayIso);
  $effect(() => {
    if (todayIso === dayOffAsOf) return;
    dayOffAsOf = todayIso;
    void refreshTimer();
  });
  const dialResetIn = $derived(Math.max(0, Math.ceil((dialResetAt - $wallClock) / 1000)));
  const dialTime = $derived(dialStart == null ? null : hhmm(new Date(dialStart)));
  const dialYesterday = $derived(dialStart != null && dialDay(dialStart, $wallClock) === 'yesterday');
  const startLabel = $derived.by(() => {
    if (!dialTime) return t('Start the shift now');
    return dialYesterday
      ? t('Start the shift yesterday at {time}', { time: dialTime })
      : t('Start the shift at {time}', { time: dialTime });
  });
  // idle: the dial's back-dated head start fills the ring as a preview
  const progress = $derived(
    running
      ? ringProgress($elapsedSeconds, target)
      : dialStart == null
        ? 0
        : ringProgress(($wallClock - dialStart) / 1000, target),
  );
  /** Lulz overtime: the fire (and ring) burn white-hot blue past the target. */
  const blueFire = $derived($lulz && running && progress > 1);
  const hue = $derived($lulz && running ? (blueFire ? 205 : 28) : haloHue(progress));
  const badge = $derived($lulz ? fireBadge(running, $elapsedSeconds, target) : null);
  /** Badge pop on a Lulz milestone. */
  let flare = $state(false);
  let flareTimer: ReturnType<typeof setTimeout> | undefined;
  $effect(() => {
    if (!$lulz) return;
    return onFx((e) => {
      if (e.kind !== 'milestone') return;
      flare = false;
      clearTimeout(flareTimer);
      // next frame, so a milestone during a running pop restarts it
      requestAnimationFrame(() => {
        flare = true;
        flareTimer = setTimeout(() => (flare = false), 900);
      });
    });
  });
  onDestroy(() => clearTimeout(flareTimer));
  const blocked = $derived(!!$pendingRecovery || $timer.recovery_pending);
  /** One-click chips for the jobs worked most recently; planned shifts don't count. */
  const recent = $derived(recentJobs($recentEntries?.filter((e) => e.date <= todayIso)));
  // a job picked under Recent jobs may be hidden from the list
  const jobOptions = $derived(withCurrent($shifts, recent.find((job) => job === ($jobDraft || '').trim())));
  /** Saved minutes this ISO week (+ the running shift); null until they're read. */
  const weekSaved = $derived(weekMinutesSaved($recentEntries, new Date($wallClock)));
  const weekLine = $derived(
    weekSaved == null ? null : weekText(weekSaved + (running ? $elapsedSeconds / 60 : 0), target),
  );
  /** The start / job / week lines are folded behind ⋯ unless opened (remembered). */
  let detailsOpen = $state(readDetailsOpen());
  function toggleDetails() {
    detailsOpen = !detailsOpen;
    writeDetailsOpen(detailsOpen);
    // the start and job editors are anchored to buttons that just folded away
    if (!detailsOpen && (edit === 'start' || edit === 'job')) edit = null;
  }
  /** "Still working?" once the shift runs 2 h past the daily target; dismissed
   *  per shift. A paused shift isn't being worked on, so it isn't asked. */
  const stillWorking = $derived(
    running && !paused && stillWorkingDue($elapsedSeconds, target) && $stillWorkingDismissed !== $timer.start_iso,
  );

  let seenBurst = $burst;
  $effect(() => {
    if ($burst === seenBurst) return;
    seenBurst = $burst;
    celebrate = true;
    clearTimeout(celebrateTimer);
    celebrateTimer = setTimeout(() => (celebrate = false), 1200);
  });
  onDestroy(() => clearTimeout(celebrateTimer));

  function startAt(time: string) {
    pickerOpen = false;
    void startShift('at', time);
  }

  async function startFromDial() {
    if ($busy) return;
    const focused = stage?.contains(document.activeElement);
    await startDialShift(dialStart);
    // the dial and face button are gone now; keep keyboard focus in the timer
    await tick();
    if (focused && running) stopBtn?.focus();
  }


  function openPicker(e?: MouseEvent) {
    e?.preventDefault();
    if (!$busy) pickerOpen = true;
  }

  // running shift: right-click on STOP ends it at a past time; the start and
  // job (status line or the same menu) can be corrected (§6.3a)
  type EditKind = 'stop' | 'start' | 'job';
  const EDITS: Record<EditKind, { title: string; field: string; action: string }> = {
    stop: { title: t('Stop at an earlier time'), field: t('Ended at'), action: t('Save shift') },
    start: { title: t('Change the start time'), field: t('Started at'), action: t('Change##verb') },
    job: { title: t('Change the job'), field: t('Job / shift'), action: t('Change##verb') },
  };
  let edit = $state<EditKind | null>(null);
  let editDraft = $state('');
  let editError = $state('');
  let editInput = $state<HTMLInputElement>();
  let startBtn = $state<HTMLButtonElement>();
  let jobBtn = $state<HTMLButtonElement>();
  // the start / job buttons are folded away unless ⋯ is open; then the editor hangs off STOP
  const editAnchor = $derived(edit === 'start' ? startBtn ?? stopBtn : edit === 'job' ? jobBtn ?? stopBtn : stopBtn);
  $effect(() => {
    if (!running) edit = null;
    // a flow starting (F5 while the menu is open asks "Stop shift?") closes the
    // menu, or it would float over that box with items that do nothing
    if ((!running || $busy) && untrack(() => stopMenu || menuAt)) {
      // STOP is disabled while busy, so focus waits for the flow to end
      if (running && untrack(() => document.activeElement?.closest('[role="menu"]'))) refocus = stopBtn;
      untrack(closeStopMenu);
    }
  });
  // STOP and Pause are disabled while busy, which drops their focus: give it
  // back to the one that had it
  let refocus: HTMLElement | undefined;
  $effect(() => {
    if ($busy) {
      const a = document.activeElement;
      if (a && (a === untrack(() => stopBtn) || a === untrack(() => pauseBtn))) refocus = a as HTMLElement;
      return;
    }
    const back = refocus;
    refocus = undefined;
    if (!back) return;
    void tick().then(() => {
      const a = document.activeElement;
      if ((!a || a === document.body) && back.isConnected) back.focus();
    });
  });

  /** STOP's menu: right-click (at the pointer), Shift+F10 or the menu key (under the bar). */
  let stopMenu = $state(false);
  let menuAt = $state<{ x: number; y: number } | null>(null);
  let menuPoint = $state<HTMLElement>();
  // bumped on each open, so a right-click while the last menu is still fading
  // out mounts a fresh one (placed at the new point, focused) instead of reviving it
  let menuSeq = $state(0);
  const stopMenuItems = $derived<MenuItem[]>([
    { id: 'stop', label: t('Stop now'), icon: 'stop', kbd: 'F5', danger: true },
    { id: 'stop-at', label: t('Stop at an earlier time…'), icon: 'clock' },
    { id: 'pause', label: paused ? t('Resume') : t('Pause'), icon: paused ? 'play' : 'pause', kbd: 'F6' },
    { id: 'start', label: t('Change the start time…'), icon: 'edit', separator: true },
    { id: 'job', label: t('Change the job…'), icon: 'list' },
  ]);

  async function openStopMenu(at: { x: number; y: number } | null) {
    if ($busy || !running) return;
    edit = null;
    menuAt = at;
    menuSeq++;
    await tick();
    stopMenu = true;
  }

  function onStopContext(e: MouseEvent) {
    e.preventDefault();
    // the point is a fixed element, so layout px under the UI zoom
    void openStopMenu(layoutPoint(e.clientX, e.clientY));
  }

  function onStopKey(e: KeyboardEvent) {
    if (e.key === 'ContextMenu' || (e.key === 'F10' && e.shiftKey)) {
      e.preventDefault();
      void openStopMenu(null);
    }
  }

  function closeStopMenu() {
    // Esc or a pick hands focus back to STOP (the pointer spot can't take it);
    // a click elsewhere keeps focus where it went
    const a = document.activeElement;
    if (!a || a === document.body || a.closest('[role="menu"]')) stopBtn?.focus();
    stopMenu = false;
    menuAt = null;
  }

  function onStopMenuPick(id: string) {
    if (id === 'stop') void stopShift('button');
    else if (id === 'stop-at') openEdit('stop');
    else if (id === 'pause') void togglePause();
    else if (id === 'start' || id === 'job') openEdit(id);
  }

  function openEdit(kind: EditKind) {
    if ($busy || !running) return;
    // a paused shift most likely ended when it was paused
    editDraft =
      kind === 'stop' ? hhmm(new Date($pausedSince ?? Date.now())) : kind === 'start' ? ($timer.start_iso ?? '').slice(11, 16) : $timer.job_shift;
    editError = '';
    edit = kind;
    void tick().then(() => editInput?.select());
  }

  async function submitEdit(e: SubmitEvent) {
    e.preventDefault();
    const kind = edit;
    if (!kind) return;
    if (kind === 'job') {
      const job = editDraft.trim();
      edit = null;
      if (job !== ($timer.job_shift || '').trim()) void adjustShift(null, job);
      return;
    }
    const time = parseTimeInput(editDraft);
    if (!time) {
      editError = t('Use HH:MM, e.g. 16:45');
      editInput?.focus();
      return;
    }
    if (kind === 'stop') {
      edit = null;
      void stopShiftAt(time);
      return;
    }
    // stays open until the start is taken, so a refused one can be corrected
    // here (a question on the way takes the focus, which closes it)
    const r = await adjustShift(time, null);
    if (edit !== 'start') return;
    if (r?.status === 'invalid') {
      editError = r.message;
      editInput?.focus();
    } else edit = null;
  }
</script>

<section bind:this={cardEl} class="timer glass" class:running class:paused class:lulz={$lulz} class:lg-fire={$lulz && running} class:celebrate aria-label={t('Timer')}>
  {#if $lulz}
    <div class="fire-box" aria-hidden="true">
      {#await loadFire() then m}
        {#if m}<m.default running={running && !paused} elapsedSeconds={$elapsedSeconds} ring={stage} />{/if}
      {/await}
    </div>
  {/if}
  <header class="top">
    <span class="eyebrow">{t('Timer')}</span>
    <span class="pill" class:on={running && !paused} class:hold={paused}>
      <span class="dot" aria-hidden="true"></span>
      {paused ? t('Paused') : running ? t('Running') : t('Idle')}
    </span>
    {#if badge}
      {#key badge.text}
        <span class="badge" class:flare class:blue={blueFire} in:fly={{ y: -6, duration: 260 }}>
          <span aria-hidden="true">{badge.emoji}</span>
          {badge.text}
        </span>
      {/key}
    {/if}
  </header>

  <div class="stage-slot">
    <div class="stage" bind:this={stage}>
      <HeroRing {progress} {running} {paused} {hue} overHue={blueFire ? 195 : null} rewind={dialRewind} targetHours={target}>
        {#if running}
          <span class="ring-label">{t('Elapsed')}</span>
          <span class="clock num" role="timer" aria-label={t('Elapsed {time}', { time: spokenDuration($elapsedSeconds) })}>
            <RollingText text={clockGlyphs($elapsedSeconds).join('')} />
          </span>
          <span class="earn" in:fade={{ duration: 200 }}>
            <span class="money num" use:tooltip={$lulz ? earningsEquivalent($liveEarnings) : null}
              ><RollingText text={formatMoney($liveEarnings)} /></span
            >
            <span class="earn-note">{t('~{money} earned so far', { money: formatMoney($liveEarnings) })}</span>
          </span>
          <span class="target num" in:fade={{ duration: 200 }}>{noBreak(targetText($elapsedSeconds, target, $wallClock, paused))}</span>
        {:else}
          <button
            type="button"
            class="face"
            class:set={dialTime}
            disabled={$busy}
            aria-label={startLabel}
            onclick={startFromDial}
          >
            <span class="ring-label">{dialTime ? (dialYesterday ? t('Yesterday at') : t('Start at')) : t('Start now')}</span>
            <span class="clock num">
              <RollingText text={dialTime ?? hhmm(new Date($wallClock)) + ':' + String(new Date($wallClock).getSeconds()).padStart(2, '0')} />
            </span>
            <span class="target num">{dialStart == null ? t('tap · or turn the ring') : agoText(dialStart, $wallClock)}</span>
          </button>
        {/if}
      </HeroRing>
      {#if !running}
        <StartDial bind:picked={dialStart} bind:dragging={dialDragging} now={$wallClock} targetHours={target} disabled={$busy} onstart={startFromDial} />
      {/if}
    </div>
  </div>

  {#snippet moreBtn()}
    <button
      type="button"
      class="more"
      class:on={detailsOpen}
      aria-expanded={detailsOpen}
      aria-label={detailsOpen ? t('Hide details') : t('Show details')}
      onclick={toggleDetails}
      use:tooltip={detailsOpen ? t('Hide details') : t('Show details')}><Icon name="more" size={18} stroke={3.5} /></button
    >
  {/snippet}
  <p class="status" class:live={running} aria-live="polite">
    {#if running && detailsOpen}
      <span class="details" in:fade={{ duration: 160 }}><button
        type="button"
        class="edit"
        bind:this={startBtn}
        disabled={$busy}
        aria-haspopup="dialog"
        aria-expanded={edit === 'start'}
        onclick={() => openEdit('start')}
        use:tooltip={t('Change the start time')}>{startedLabel}</button
      ><span class="sep">·</span><button
        type="button"
        class="edit"
        bind:this={jobBtn}
        disabled={$busy}
        aria-haspopup="dialog"
        aria-expanded={edit === 'job'}
        onclick={() => openEdit('job')}
        use:tooltip={t('Change the job')}><strong>{$timer.job_shift || '—'}</strong></button
      ><span class="sep">·</span>{#if $pausedSince !== null}<span class="num">{pausedLabel}</span>{:else}<span class="dots">{t('running')}</span>{/if}</span
      >{@render moreBtn()}
    {:else if running}
      {#if $pausedSince !== null}<span class="num" in:fade={{ duration: 160 }}>{pausedLabel}</span>{/if}
      {@render moreBtn()}
    {:else if dialTime}
      <Rich text={dialYesterday ? t('Starts yesterday at {time}') : t('Starts at {time}')}>{#snippet time()}<strong class="num">{dialTime}</strong>{/snippet}</Rich><span class="sep">·</span><button
        type="button"
        class="link"
        onclick={() => (dialStart = null)}>{t('Back to now')}{#if dialResetIn <= 10 && !dialDragging}<span class="num" aria-hidden="true"> {t('({n}s)', { n: dialResetIn })}</span>{/if}</button
      >
    {:else}
      {idleGreeting(new Date($wallClock), $timer.day_off)}{#if weekLine}{@render moreBtn()}{/if}
    {/if}
  </p>
  {#if weekLine && detailsOpen}<p class="week num" in:fade={{ duration: 160 }}>{noBreak(weekLine)}</p>{/if}

  {#if stillWorking}
    <div class="still" role="status" transition:fade={{ duration: 200 }}>
      <Icon name="warning" size={16} />
      <span><strong>{t('Still working?')}</strong> {noBreak(stillWorkingText($elapsedSeconds, target))}</span>
      <button type="button" class="link" disabled={$busy} onclick={() => openEdit('stop')}>{t('Stop at…')}</button>
      <button type="button" class="link" onclick={() => stillWorkingDismissed.set($timer.start_iso)}>{t('Keep going')}</button>
    </div>
  {/if}

  <div class="controls" bind:this={controlsEl}>
    {#if running}
      <div class="stop-row" in:fly={{ y: 8, duration: 260 }}>
        <button
          bind:this={stopBtn}
          class="cta stop"
          type="button"
          disabled={$busy}
          aria-keyshortcuts="F5 Shift+F10"
          onclick={() => void stopShift('button')}
          oncontextmenu={onStopContext}
          onkeydown={onStopKey}
          use:tooltip={t('Right-click to stop at an earlier time')}
        >
          <span class="cta-bg" aria-hidden="true"></span>
          <Icon name="stop" size={20} />
          <span>{t('STOP')}</span>
          <Kbd keys="F5" />
        </button>
      </div>
      <button
        bind:this={pauseBtn}
        class="pause"
        class:resume={paused}
        type="button"
        disabled={$busy}
        aria-keyshortcuts="F6"
        onclick={() => void togglePause()}
        in:fly={{ y: 8, duration: 260 }}
      >
        <Icon name={paused ? 'play' : 'pause'} size={15} />
        <span>{paused ? t('Resume') : t('Pause')}</span>
        <Kbd keys="F6" />
      </button>
      <span class="sr-only">{formatClock($elapsedSeconds)}</span>
    {:else}
      <div class="idle" in:fly={{ y: 8, duration: 260 }}>
        {#if blocked}
          <div class="blocked" role="note">
            <Icon name="warning" size={16} />
            <span>{t('An unfinished shift needs a decision first.')}</span>
            <button type="button" class="link" onclick={() => void offerRecovery()}>{t('Review')}</button>
          </div>
        {/if}
        <div class="job">
          <Combobox id="timer-job" label={t('Job / shift')} bind:value={$jobDraft} options={jobOptions} placeholder={t('Job / shift')} />
        </div>
        {#if recent.length}
          <div class="recent" role="group" aria-label={t('Recent jobs')}>
            {#each recent as job (job)}
              <button
                type="button"
                class="chip"
                class:on={job === ($jobDraft || '').trim()}
                aria-pressed={job === ($jobDraft || '').trim()}
                disabled={$busy}
                onclick={() => jobDraft.set(job)}>{job}</button
              >
            {/each}
          </div>
        {/if}
        <div class="start-row">
          <button class="cta start" type="button" disabled={$busy} onclick={() => void startShift('now')}>
            <span class="cta-bg" aria-hidden="true"></span>
            <Icon name="play" size={20} />
            <span>{t('START NOW')}</span>
            <Kbd keys="F5" />
          </button>
          <div class="split" role="group" aria-label={t('Start at a set time')}>
            <button
              type="button"
              class="at"
              disabled={$busy}
              onclick={() => void startShift('at', $timer.default_start_time)}
              oncontextmenu={openPicker}
              use:tooltip={t('Start from your default time (right-click to pick)')}
            >
              <span aria-hidden="true">⏰</span>
              <span class="num">{$timer.default_start_time}</span>
            </button>
            <button
              type="button"
              class="drop"
              bind:this={pickerBtn}
              disabled={$busy}
              aria-label={t('Pick a start time')}
              aria-haspopup="dialog"
              aria-expanded={pickerOpen}
              onclick={() => openPicker()}
            >
              <Icon name="chevron-down" size={16} />
            </button>
          </div>
        </div>
      </div>
    {/if}
  </div>
  {#if $settings.ui_prefs.pet === 'familiar' || $settings.ui_prefs.pet === 'wizard'}
    <PetCompanion card={cardEl} ring={stage} controls={controlsEl} />
  {:else if !$settings.ui_prefs.pet_hint_seen && !blocked}
    <PetHint card={cardEl} />
  {/if}
</section>

{#if pickerOpen}
  <Popover anchor={pickerBtn} onclose={() => (pickerOpen = false)} placement="bottom-end" label={t('Pick a start time')}>
    <TimePicker value={$timer.default_start_time} label={t('Start time')} onpick={startAt} />
  </Popover>
{/if}

{#if menuAt}
  <span class="menu-point" bind:this={menuPoint} style="left: {menuAt.x}px; top: {menuAt.y}px" aria-hidden="true"></span>
{/if}
{#key menuSeq}
  {#if stopMenu}
    <Menu
      anchor={menuAt && menuPoint ? menuPoint : stopBtn}
      items={stopMenuItems}
      label={t('Stop options')}
      placement="bottom-start"
      onselect={onStopMenuPick}
      onclose={closeStopMenu}
    />
  {/if}
{/key}

{#if edit}
  {@const e = EDITS[edit]}
  <Popover anchor={editAnchor} onclose={() => (edit = null)} placement="bottom-start" label={e.title}>
    <form class="edit-form" onsubmit={submitEdit}>
      <label for="timer-edit">{e.field}</label>
      <div class="edit-row">
        {#if edit === 'job'}
          <TextInput id="timer-edit" size="sm" bind:el={editInput} bind:value={editDraft} list="timer-edit-jobs" placeholder={t('Job / shift')} />
          <datalist id="timer-edit-jobs">
            {#each withCurrent($shifts, $timer.job_shift) as s (s)}<option value={s}></option>{/each}
          </datalist>
        {:else}
          <TextInput
            id="timer-edit"
            size="sm"
            mono
            bind:el={editInput}
            bind:value={editDraft}
            invalid={!!editError}
            placeholder={t('HH:MM')}
            aria-describedby={editError ? 'timer-edit-err' : undefined}
            oninput={() => (editError = '')}
          />
        {/if}
        <Button type="submit" size="sm" variant={edit === 'stop' ? 'danger' : 'primary'}>{e.action}</Button>
      </div>
      {#if editError}<p id="timer-edit-err" class="edit-err" role="alert">{editError}</p>{/if}
    </form>
  </Popover>
{/if}

<style>
  .timer {
    position: relative;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 14px;
    padding: 18px 22px 22px;
    border-radius: var(--radius-xl);
    overflow: hidden;
    isolation: isolate;
  }
  .top {
    align-self: stretch;
    display: flex;
    align-items: center;
    gap: 10px;
    min-height: 28px;
  }
  .eyebrow {
    font-size: var(--fs-xs);
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.14em;
    color: var(--text-subtle);
    margin-right: auto;
  }
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 4px 10px;
    border-radius: var(--radius-pill);
    background: var(--neutral-fill);
    color: var(--text-muted);
    font-size: var(--fs-xs);
    font-weight: 600;
  }
  .pill.on {
    background: color-mix(in srgb, var(--success) 18%, transparent);
    color: var(--success-text);
  }
  .pill.hold {
    background: color-mix(in srgb, var(--amber) 16%, transparent);
    color: var(--warning-text);
  }
  .dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: currentColor;
    opacity: 0.6;
  }
  .pill.on .dot {
    opacity: 1;
    box-shadow: 0 0 0 0 currentColor;
    animation: pulse 1.8s var(--ease-out) infinite;
  }
  @keyframes pulse {
    0% {
      box-shadow: 0 0 0 0 color-mix(in srgb, var(--success) 70%, transparent);
    }
    100% {
      box-shadow: 0 0 0 8px transparent;
    }
  }
  .badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    border-radius: var(--radius-pill);
    font-size: var(--fs-xs);
    font-weight: 700;
    /* deep enough at both ends for the light text to clear 4.5:1 */
    color: #fff7d6;
    background: linear-gradient(135deg, #b23c00, #9b1c1c);
    box-shadow: 0 4px 16px -4px rgba(255, 93, 42, 0.7);
  }
  .badge.blue {
    color: #f0f9ff;
    background: linear-gradient(135deg, #0369a1, #4338ca);
    box-shadow: 0 4px 16px -4px rgba(56, 189, 248, 0.75);
  }
  .badge.flare {
    animation: badge-flare 0.8s var(--ease-spring);
  }
  @keyframes badge-flare {
    25% {
      transform: scale(1.22) rotate(-4deg);
      filter: brightness(1.5) saturate(1.3);
      box-shadow: 0 0 22px 2px rgba(255, 209, 102, 0.85);
    }
    55% {
      transform: scale(0.96) rotate(2deg);
    }
  }
  .badge.blue.flare {
    animation-name: badge-flare-blue;
  }
  @keyframes badge-flare-blue {
    25% {
      transform: scale(1.22) rotate(-4deg);
      filter: brightness(1.5) saturate(1.3);
      box-shadow: 0 0 22px 2px rgba(125, 211, 252, 0.9);
    }
    55% {
      transform: scale(0.96) rotate(2deg);
    }
  }

  /* Gets what's left of the card's height, so on short windows (down to the
     700×560 minimum) the ring shrinks instead of the controls being clipped. */
  .stage-slot {
    align-self: stretch;
    flex: 0 1 324px;
    min-height: 150px;
    display: flex;
    justify-content: center;
    align-items: flex-start;
    container-type: size;
  }
  .stage {
    position: relative;
    width: min(100cqw, 100cqh - 4px, 320px);
    margin-top: 4px;
    container-type: inline-size;
  }
  /* Lulz fire: the whole card, under the content, clipped to its corners */
  .fire-box {
    position: absolute;
    inset: 0;
    z-index: -1;
    border-radius: inherit;
    overflow: hidden;
    pointer-events: none;
  }
  .ring-label {
    font-size: var(--fs-xs);
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.16em;
    color: var(--text-subtle);
  }
  /* a small ring: one line each, or the label climbs onto the ring */
  @container (max-width: 170px) {
    .ring-label {
      letter-spacing: 0.04em;
      white-space: nowrap;
    }
  }
  .clock {
    /* Sized to the ring so the digits stay inside the inner circle. */
    font-size: 13cqi;
    font-weight: 650;
    letter-spacing: -0.02em;
    line-height: 1.1;
    margin: 2px 0 4px;
    color: var(--text);
  }
  /* Glow rather than gradient text: background-clip:text can't reach the
     RollingText strips (masked/transformed layers) and they render invisible.
     drop-shadow, not text-shadow: each digit slot clips its own text-shadow
     into a visible box. */
  .running .clock {
    color: color-mix(in srgb, var(--text) 85%, var(--accent));
    filter: drop-shadow(0 0 10px color-mix(in srgb, var(--accent) 45%, transparent));
  }
  /* paused: the digits step back with the ring, but stay readable */
  .paused .clock {
    color: var(--text-muted);
    filter: none;
  }
  .paused .money {
    color: var(--text-muted);
  }
  .clock,
  .money {
    transition: color var(--dur-med) var(--ease-out);
  }
  .face {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    /* fills the inner disc of the ring (r 84 of 240) */
    width: 66cqi;
    aspect-ratio: 1;
    border: 0;
    border-radius: 50%;
    background: transparent;
    color: inherit;
    font: inherit;
    cursor: pointer;
    transition:
      transform var(--dur-fast) var(--ease-out),
      background var(--dur-med) var(--ease-out),
      box-shadow var(--dur-med) var(--ease-out);
  }
  .face:hover:not(:disabled) {
    background: color-mix(in srgb, var(--success) 9%, transparent);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--success) 35%, transparent);
  }
  .face:hover:not(:disabled) .ring-label,
  .face.set .ring-label {
    color: var(--success-text);
  }
  .face:active:not(:disabled) {
    transform: scale(0.96);
  }
  .face:disabled {
    cursor: progress;
  }
  .face:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: -4px;
  }
  .earn {
    display: flex;
    flex-direction: column;
    align-items: center;
  }
  .money {
    font-size: var(--fs-lg);
    font-weight: 650;
    color: var(--success-text);
  }
  .earn-note {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .target {
    margin-top: 4px;
    font-size: var(--fs-xs);
    color: var(--text-subtle);
  }

  .status {
    margin: 0;
    min-height: 1.4em;
    font-size: var(--fs-sm);
    color: var(--text-muted);
    text-align: center;
  }
  .status strong {
    color: var(--text);
    font-weight: 600;
  }
  .sep {
    margin: 0 8px;
    opacity: 0.5;
  }
  .dots::after {
    content: '…';
  }
  /* ⋯ folds the start / job / week lines away */
  .more {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 26px;
    height: 22px;
    margin-left: 6px;
    padding: 0;
    border: 0;
    border-radius: var(--radius-pill);
    background: none;
    color: var(--text-subtle);
    vertical-align: middle;
    cursor: pointer;
  }
  .status > .more:only-child {
    margin-left: 0;
  }
  .more:hover,
  .more.on {
    background: var(--neutral-fill);
    color: var(--text);
  }
  .more:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .controls {
    align-self: stretch;
    display: flex;
    flex-direction: column;
    align-items: center;
  }
  .idle {
    width: min(100%, 380px);
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .blocked {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 12px;
    border-radius: var(--radius-sm);
    background: color-mix(in srgb, var(--amber) 14%, transparent);
    color: var(--warning-text);
    font-size: var(--fs-sm);
  }
  .blocked span {
    flex: 1;
  }
  .week {
    margin: -8px 0 0;
    font-size: var(--fs-xs);
    color: var(--text-subtle);
    text-align: center;
  }
  .recent {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: -4px;
  }
  .chip {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    padding: 3px 10px;
    border: 0;
    border-radius: var(--radius-pill);
    background: var(--neutral-fill);
    color: var(--text-muted);
    font: inherit;
    font-size: var(--fs-xs);
    cursor: pointer;
  }
  .chip:hover:not(:disabled),
  .chip.on {
    color: var(--text);
  }
  .chip.on {
    background: color-mix(in srgb, var(--accent) 22%, transparent);
  }
  .still {
    align-self: stretch;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 8px;
    padding: 8px 12px;
    border-radius: var(--radius-sm);
    background: color-mix(in srgb, var(--amber) 14%, transparent);
    color: var(--warning-text);
    font-size: var(--fs-sm);
  }
  .still span {
    flex: 1 1 12em;
  }
  .link {
    background: none;
    border: 0;
    padding: 2px 4px;
    color: inherit;
    font: inherit;
    font-weight: 700;
    text-decoration: underline;
    cursor: pointer;
  }
  .start-row {
    display: flex;
    gap: 10px;
  }
  /* start time and job in the running status line open a small editor */
  .edit {
    background: none;
    border: 0;
    padding: 2px 2px;
    color: inherit;
    font: inherit;
    text-decoration: underline dotted;
    text-underline-offset: 3px;
    cursor: pointer;
  }
  .edit:hover:not(:disabled) {
    color: var(--text);
    text-decoration-style: solid;
  }
  .edit:disabled {
    cursor: progress;
  }
  .edit:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
    border-radius: 4px;
  }
  .edit-form {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 12px;
    width: 250px;
  }
  .edit-form label {
    font-size: var(--fs-xs);
    color: var(--text-muted);
  }
  .edit-row {
    display: flex;
    gap: 8px;
    align-items: center;
  }
  .edit-row > :global(.field-box) {
    flex: 1;
    min-width: 0;
  }
  .edit-err {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--danger-text);
  }

  .cta {
    position: relative;
    flex: 1;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    min-height: 52px;
    padding: 0 22px;
    border: 0;
    border-radius: var(--radius-lg);
    font: inherit;
    font-size: var(--fs-md);
    font-weight: 800;
    letter-spacing: 0.08em;
    color: #fff;
    cursor: pointer;
    overflow: hidden;
    isolation: isolate;
    transition:
      transform var(--dur-fast) var(--ease-out),
      box-shadow var(--dur-med) var(--ease-out),
      filter var(--dur-fast) var(--ease-out);
  }
  .cta > :global(*) {
    position: relative;
  }
  .cta :global(.kbd),
  .cta :global(kbd) {
    font-size: var(--fs-xs);
    letter-spacing: 0;
  }
  /* the grey keycap is unreadable on the coloured bars */
  .cta :global(kbd) {
    background: rgba(255, 255, 255, 0.18);
    border-color: rgba(255, 255, 255, 0.3);
    color: inherit;
  }
  .cta-bg {
    position: absolute !important;
    inset: 0;
    z-index: -1;
    border-radius: inherit;
  }
  .start .cta-bg {
    background: linear-gradient(135deg, var(--success-strong-2), var(--success-strong) 55%, #0e9f8e);
  }
  .start {
    color: var(--on-success);
    box-shadow:
      0 10px 28px -10px var(--success-glow),
      inset 0 1px 0 rgba(255, 255, 255, 0.35);
  }
  .stop-row {
    width: min(100%, 380px);
    display: flex;
  }
  /* Quiet under STOP; while paused it is Resume, the one to press. The box
     is the same either way, so nothing moves. */
  .pause {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    min-width: 136px;
    height: 34px;
    margin-top: 10px;
    padding: 0 14px;
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-muted);
    font: inherit;
    font-size: var(--fs-sm);
    font-weight: 600;
    cursor: pointer;
    transition:
      background var(--dur-med) var(--ease-out),
      color var(--dur-med) var(--ease-out),
      box-shadow var(--dur-med) var(--ease-out);
  }
  .pause:hover:not(:disabled) {
    background: var(--neutral-fill);
    color: var(--text);
  }
  .pause.resume,
  .pause.resume:hover:not(:disabled) {
    background: linear-gradient(135deg, var(--accent-strong), var(--accent-strong-2));
    color: var(--on-accent);
    box-shadow: 0 8px 22px -10px var(--accent);
  }
  .pause.resume:hover:not(:disabled) {
    box-shadow: 0 10px 26px -8px var(--accent);
  }
  .pause:disabled {
    cursor: progress;
  }
  .pause:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }
  .pause.resume :global(kbd) {
    background: rgba(255, 255, 255, 0.18);
    border-color: rgba(255, 255, 255, 0.3);
    color: inherit;
  }
  .menu-point {
    position: fixed;
    width: 0;
    height: 0;
    pointer-events: none;
  }
  .stop {
    min-height: 56px;
    box-shadow:
      0 12px 32px -10px var(--danger-glow),
      inset 0 1px 0 rgba(255, 255, 255, 0.25);
  }
  .stop {
    color: var(--on-danger);
    text-shadow: 0 1px 1px rgba(0, 0, 0, 0.2);
  }
  /* The light rose stop only tints the corner: from 30% on, where the
     label sits, white text keeps 4.5:1 (it was ~3:1 on #fb7185). */
  .stop .cta-bg {
    background: linear-gradient(135deg, #f43f5e, var(--danger-strong) 30%, var(--danger-strong-2));
  }
  .cta:hover:not(:disabled) {
    transform: translateY(-2px);
    filter: brightness(1.06) saturate(1.1);
  }
  .start:hover:not(:disabled) {
    box-shadow:
      0 16px 36px -10px var(--success-glow),
      inset 0 1px 0 rgba(255, 255, 255, 0.35);
  }
  .stop:hover:not(:disabled) {
    box-shadow:
      0 16px 40px -10px var(--danger-glow),
      inset 0 1px 0 rgba(255, 255, 255, 0.25);
    /* no brightening: it would pull the label under 4.5:1 */
    filter: saturate(1.1);
  }
  .cta:active:not(:disabled) {
    transform: translateY(0) scale(0.97);
  }
  .cta:disabled {
    cursor: progress;
    filter: saturate(0.6) brightness(0.9);
  }
  .cta:focus-visible,
  .split button:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 3px;
  }

  /* Lulz: STOP catches fire on hover */
  .lulz .stop::before {
    content: '';
    position: absolute;
    inset: -40% -10% 0;
    z-index: -1;
    background:
      radial-gradient(40% 60% at 20% 100%, #ffd166, transparent 70%),
      radial-gradient(35% 70% at 50% 100%, #ff9f1c, transparent 70%),
      radial-gradient(40% 60% at 80% 100%, #ff5d2a, transparent 70%);
    opacity: 0;
    transform: translateY(30%);
    transition:
      opacity var(--dur-med) var(--ease-out),
      transform var(--dur-med) var(--ease-out);
  }
  .lulz .stop:hover::before {
    opacity: 0.95;
    transform: none;
    animation: flicker 0.6s steps(3) infinite alternate;
  }
  @keyframes flicker {
    to {
      transform: translateY(-4%) scaleY(1.08);
    }
  }

  .split {
    display: flex;
    border-radius: var(--radius-lg);
    border: 1px solid var(--glass-border);
    background: var(--field-bg);
    overflow: hidden;
  }
  .split button {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    border: 0;
    background: transparent;
    color: var(--text);
    font: inherit;
    font-weight: 600;
    cursor: pointer;
    transition: background var(--dur-fast) var(--ease-out);
  }
  .split button:hover:not(:disabled) {
    background: var(--neutral-fill-hover);
  }
  .split button:disabled {
    opacity: 0.6;
    cursor: progress;
  }
  .at {
    padding: 0 12px 0 14px;
  }
  .drop {
    padding: 0 12px;
    border-left: 1px solid var(--glass-border) !important;
    color: var(--text-muted) !important;
  }

  /* clock-out flourish */
  .celebrate .stage {
    animation: pop 0.9s var(--ease-spring);
  }
  @keyframes pop {
    30% {
      transform: scale(1.04);
    }
    100% {
      transform: none;
    }
  }

  /* the smallest window has no room for the hint under STOP and Pause; it's
     still there while idle and in a taller window */
  @media (max-height: 600px) {
    .timer.running :global(.pet-hint) {
      display: none;
    }
  }

  @media (max-width: 420px) {
    .start-row {
      flex-direction: column;
    }
    .split {
      min-height: 44px;
    }
    .split .at {
      flex: 1;
      justify-content: center;
    }
  }
</style>
