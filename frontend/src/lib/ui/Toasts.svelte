<script lang="ts">
  import { onDestroy, tick } from 'svelte';
  import { t } from '../i18n';
  import { noBreak } from '../time';
  import { dismiss, runToastAction, toasts, type Toast } from '../stores/toasts';
  import { modalOpen, pageVisible, windowFocused } from '../stores/app';
  import { fly, flip } from '../motion';
  import { portal } from './actions';
  import Icon, { type IconName } from './Icon.svelte';
  import { liquidGlass } from '../glass/liquidGlass';
  import { createToastTimers } from './toastTimers';
  import { placeOverModal } from './toastLift';

  /** Under the top bar instead of at the bottom: START is down there while
   *  only the Timer shows. An open modal wins. */
  let { atTop = false }: { atTop?: boolean } = $props();
  const top = $derived(atTop && $modalOpen === 0);

  // per-toast countdowns; paused while hovered, focused or the window is away
  const timers = createToastTimers(dismiss);
  let stackEl = $state<HTMLElement>();

  // px from the bottom of the window that keeps an open modal's buttons free
  let overModal = $state<number | null>(null);
  $effect(() => {
    if ($modalOpen === 0 || !stackEl) return;
    const stack = stackEl;
    let stop: (() => void) | undefined;
    let gone = false;
    // the modal is counted before it is on the page
    void tick().then(() => {
      if (!gone) stop = placeOverModal(stack, (px) => (overModal = px));
    });
    return () => {
      gone = true;
      stop?.();
    };
  });

  $effect(() => {
    timers.sync($toasts);
  });
  $effect(() => {
    timers.hold('away', !$windowFocused || !$pageVisible);
  });

  function focusOut(e: FocusEvent) {
    const next = e.relatedTarget as Node | null;
    if (!next || !stackEl?.contains(next)) timers.hold('focus', false);
  }

  onDestroy(() => timers.destroy());

  const ICONS: Record<Toast['tone'], IconName> = {
    info: 'info',
    success: 'success',
    warning: 'warning',
    error: 'error',
  };
</script>

<!-- on <body>, like the modals: #app is its own stacking context, so from in
     there the toasts would be under an open sheet -->
<section
  use:portal
  bind:this={stackEl}
  class="toasts"
  class:over-modal={$modalOpen > 0}
  class:at-top={top}
  style:--over-modal={overModal === null ? null : `${overModal}px`}
  aria-label={t('Notifications')}
  onpointerenter={() => timers.hold('hover', true)}
  onpointerleave={() => timers.hold('hover', false)}
  onfocusin={() => timers.hold('focus', true)}
  onfocusout={focusOut}
>
  <div aria-live="polite" aria-atomic="false" class="stack">
    {#each $toasts as item (item.id)}
      <div
        class="toast glass glass-strong lg-float {item.tone}"
        role={item.tone === 'error' ? 'alert' : 'status'}
        in:fly={{ y: top ? -16 : 16 }}
        out:fly={{ y: top ? -8 : 8, duration: 160 }}
        animate:flip
        use:liquidGlass={'toast'}
      >
        <span class="ic"><Icon name={ICONS[item.tone]} size={18} /></span>
        <span class="msg">{noBreak(item.message)}</span>
        {#if item.count > 1}
          <span class="count"><span aria-hidden="true">×{item.count}</span><span class="sr-only">{t('({n} times)', { n: item.count })}</span></span>
        {/if}
        {#if item.action}
          <button type="button" class="action" onclick={() => runToastAction(item.id)}>{item.label}</button>
        {/if}
        <button type="button" class="close" aria-label={t('Dismiss')} onclick={() => dismiss(item.id)}>
          <Icon name="x" size={15} />
        </button>
      </div>
    {/each}
  </div>
</section>

<style>
  .toasts {
    position: fixed;
    left: 50%;
    /* --toast-lift: the height of the Shifts footer (toastLift.ts) */
    --bottom: calc(20px + var(--toast-lift, 0px));
    bottom: var(--bottom);
    transform: translateX(-50%);
    z-index: 200;
    /* %, not vw: the UI zoom does not shrink vw */
    width: min(520px, calc(100% - 32px));
    pointer-events: none;
    transition: bottom var(--dur-fast);
  }
  /* Clear of the modal's buttons (placeOverModal). */
  .over-modal {
    bottom: var(--over-modal, 100px);
  }
  /* 8px under the top bar (App.svelte: 56px high, 12px from the edge) */
  .at-top {
    top: 76px;
    bottom: auto;
  }
  .stack {
    display: flex;
    flex-direction: column;
    gap: 8px;
    align-items: center;
  }
  .toast {
    pointer-events: auto;
    display: flex;
    align-items: center;
    gap: 10px;
    width: 100%;
    padding: 10px 10px 10px 14px;
    border-radius: var(--radius-md);
    box-shadow: inset 0 1px 0 var(--glass-highlight), var(--shadow-lg);
    font-size: var(--fs-sm);
  }
  .ic {
    display: grid;
    color: var(--info-text);
  }
  .success .ic {
    color: var(--success-text);
  }
  .warning .ic {
    color: var(--warning-text);
  }
  .error .ic {
    color: var(--danger-text);
  }
  .msg {
    flex: 1;
    min-width: 0;
    line-height: 1.4;
    white-space: pre-line;
  }
  .count {
    flex: none;
    padding: 2px 7px;
    border-radius: var(--radius-pill);
    background: var(--neutral-fill);
    color: var(--text-muted);
    font-size: var(--fs-xs);
    font-weight: 650;
    font-variant-numeric: tabular-nums;
  }
  .action {
    border: 0;
    border-radius: 9px;
    padding: 6px 12px;
    background: color-mix(in srgb, var(--accent) 20%, transparent);
    color: var(--accent-text);
    font-weight: 650;
    cursor: pointer;
    transition: background-color var(--dur-fast);
  }
  .action:hover {
    background: color-mix(in srgb, var(--accent) 32%, transparent);
  }
  .close {
    display: grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border: 0;
    border-radius: 8px;
    background: transparent;
    color: var(--text-muted);
    cursor: pointer;
  }
  .close:hover {
    background: var(--neutral-fill-hover);
    color: var(--text);
  }
</style>
