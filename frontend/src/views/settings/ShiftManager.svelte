<script lang="ts">
  import { onDestroy, onMount, tick } from 'svelte';
  import { onEvent } from '../../lib/api/events';
  import type { JobShift } from '../../lib/api/types';
  import { t, tn } from '../../lib/i18n';
  import { moved, sameShift } from '../../lib/jobShifts';
  import { flip } from '../../lib/motion';
  import { timer } from '../../lib/stores/timer';
  import Button from '../../lib/ui/Button.svelte';
  import Icon from '../../lib/ui/Icon.svelte';
  import TextInput from '../../lib/ui/TextInput.svelte';
  import { layoutPoint } from '../../lib/zoom';
  import { hideShift, loadShifts, namesSettled, onShiftChanged, renameShift, reorderShifts, shiftRows, shiftsError, unhideShift, type ShiftChanged } from './shiftFlow';

  /** The list under Settings → Job shifts. Unlike the form around it, what
   *  is changed here is saved at once. */
  let { current = '', onchange }: { current?: string; onchange: ShiftChanged } = $props();

  onMount(() => {
    void loadShifts();
    const offs = [
      onShiftChanged((name, now) => onchange(name, now)),
      // a shift saved or deleted meanwhile may be a name's first or last use
      onEvent('data:changed', () => void loadShifts()),
    ];
    return () => offs.forEach((f) => f());
  });

  /** The order on screen while a row is dragged. */
  let dragOrder = $state<string[] | null>(null);
  const saved = $derived(($shiftRows ?? []).filter((s) => !s.hidden));
  const hidden = $derived(($shiftRows ?? []).filter((s) => s.hidden));
  const visible = $derived(dragOrder ? dragOrder.flatMap((n) => saved.find((s) => s.name === n) ?? []) : saved);

  let list = $state<HTMLUListElement>();
  let said = $state('');
  let showHidden = $state(false);
  let busy = $state(false);

  const names = () => visible.map((s) => s.name);
  const act = (i: number, what: string) =>
    list?.children[i]?.querySelector<HTMLButtonElement>(`[data-act="${what}"]:not(:disabled)`);

  // ── Rename in place ──
  let editing = $state<string | null>(null);
  let draft = $state('');
  let error = $state('');

  function startRename(name: string) {
    editing = name;
    draft = name;
    error = '';
  }

  async function stopRename(name: string) {
    editing = null;
    error = '';
    await tick();
    act(visible.findIndex((s) => sameShift(s.name, name)), 'rename')?.focus();
  }

  let renaming: Promise<boolean> | null = null;
  /** False when it wasn't renamed; the field then stays open. */
  const rename = (name: string) => (renaming ??= finishRename(name).finally(() => (renaming = null)));

  async function finishRename(name: string): Promise<boolean> {
    if (draft.trim() === name) {
      await stopRename(name);
      return true;
    }
    busy = true;
    try {
      const r = await renameShift(name, draft);
      if (r.done) {
        said = t('Renamed to {name}', { name: r.name });
        await stopRename(r.name);
      } else {
        error = r.error ?? '';
        document.getElementById('set-shift-name')?.focus();
      }
      return r.done;
    } finally {
      busy = false;
    }
  }

  /** A name is typed in the rename field that the list doesn't have yet. */
  export const pending = () => editing !== null && draft.trim() !== editing && saved.some((s) => s.name === editing);

  /** Save counts as the field's Rename. False when it wasn't renamed. */
  export const commitRename = async (): Promise<boolean> => !pending() || rename(editing!);

  function onRenameKey(e: KeyboardEvent, name: string) {
    if (e.key !== 'Enter' && e.key !== 'Escape') return;
    e.preventDefault(); // Escape would leave Settings
    e.stopPropagation();
    void (e.key === 'Enter' ? rename(name) : stopRename(name));
  }

  // ── Hide and show ──
  /** By an entry or the running shift. Any other name is removed, not hidden. */
  const inUse = (row: JobShift) => row.uses > 0 || ($timer.running && sameShift($timer.job_shift, row.name));
  async function hide(row: JobShift, i: number) {
    if (busy) return;
    busy = true;
    try {
      if (!(await hideShift(row))) return;
      await tick();
      if (list?.contains(document.activeElement)) return; // already on another row
      // the row is gone: stay at the same spot in the list
      const at = Math.min(i, visible.length - 1);
      (act(at, 'hide') ?? act(at, 'rename'))?.focus();
    } finally {
      busy = false;
    }
  }

  async function unhide(name: string) {
    if (busy) return;
    busy = true;
    try {
      if (!(await unhideShift(name))) return;
      said = t('{name} is back in the list', { name });
      await tick();
      act(visible.findIndex((s) => s.name === name), 'hide')?.focus();
    } finally {
      busy = false;
    }
  }

  // ── Order ──
  const place = (name: string) => (said = t('{name}, {place} of {total}', { name, place: names().indexOf(name) + 1, total: visible.length }));

  async function move(row: number, dir: 1 | -1) {
    const { name } = visible[row];
    await namesSettled(); // a hide that is still running changes the list
    const i = names().indexOf(name);
    if (i < 0 || !visible[i + dir]) return;
    void reorderShifts(moved(names(), i, i + dir));
    place(name);
    await tick();
    // the move takes the focus off the button, and an end row has only one
    const what = dir < 0 ? 'up' : 'down';
    (act(i + dir, what) ?? act(i + dir, dir < 0 ? 'down' : 'up'))?.focus();
  }

  let dragging = $state<string | null>(null);
  let endDrag: (() => void) | undefined;
  onDestroy(() => endDrag?.());

  /** Follows the pointer on the window: moving the row in the page would
   *  end a pointer capture on its handle. */
  function startDrag(e: PointerEvent, name: string) {
    if (e.button !== 0 || dragging !== null || busy) return;
    e.preventDefault(); // no text selection
    editing = null;
    dragging = name;
    dragOrder = names();
    const id = e.pointerId;
    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== id || !list || !dragOrder) return;
      const { y } = layoutPoint(ev.clientX, ev.clientY, list.getBoundingClientRect());
      const rows = [...list.children] as HTMLElement[];
      const over = rows.findIndex((el) => y < el.offsetTop + el.offsetHeight);
      const from = dragOrder.indexOf(name);
      const to = over < 0 ? rows.length - 1 : over;
      if (to !== from) dragOrder = moved(dragOrder, from, to);
    };
    const drop = (ev: PointerEvent) => {
      if (ev.pointerId !== id) return;
      const order = dragOrder;
      const changed = !!order && order.join('\n') !== saved.map((s) => s.name).join('\n');
      if (changed) void reorderShifts(order);
      endDrag?.();
      if (changed) place(name);
    };
    const cancel = (ev: PointerEvent) => ev.pointerId === id && endDrag?.();
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key !== 'Escape') return;
      ev.preventDefault();
      ev.stopPropagation();
      endDrag?.();
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', drop);
    window.addEventListener('pointercancel', cancel);
    window.addEventListener('keydown', onKey, true);
    endDrag = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', drop);
      window.removeEventListener('pointercancel', cancel);
      window.removeEventListener('keydown', onKey, true);
      dragging = dragOrder = null;
      endDrag = undefined;
    };
  }
</script>

<div class="shifts">
  <div class="title">{t('Your shifts')}</div>
  {#if $shiftsError !== null}
    <p class="error" role="alert"><Icon name="warning" size={13} /> {t('Could not read the list. {error}', { error: $shiftsError })}</p>
  {/if}
  <ul bind:this={list} class="rows" class:dragging={dragging !== null} aria-label={t('Your shifts')}>
    {#each visible as row, i (row.name)}
      <li class:held={dragging === row.name} animate:flip={{ duration: 160 }}>
        {#if editing === row.name}
          <div class="edit">
            <!-- svelte-ignore a11y_autofocus -->
            <TextInput
              id="set-shift-name"
              bind:value={draft}
              size="sm"
              autofocus
              invalid={!!error}
              aria-label={t('New name for {name}', { name: row.name })}
              aria-describedby={error ? 'set-shift-name-error' : undefined}
              oninput={() => (error = '')}
              onkeydown={(e: KeyboardEvent) => onRenameKey(e, row.name)}
            />
            <Button variant="secondary" size="sm" onclick={() => rename(row.name)}>{t('Rename')}</Button>
            <Button variant="ghost" size="sm" onclick={() => stopRename(row.name)}>{t('Cancel')}</Button>
          </div>
          {#if error}
            <p id="set-shift-name-error" class="error" role="alert"><Icon name="warning" size={13} /> {error}</p>
          {/if}
        {:else}
          <!-- the up and down buttons do the same from the keyboard -->
          <span class="grip" aria-hidden="true" onpointerdown={(e) => startDrag(e, row.name)}><Icon name="grip" size={16} /></span>
          <span class="name" title={row.name}>{row.name}</span>
          {#if sameShift(row.name, current)}<span class="tag">{t('Default')}</span>{/if}
          <span class="acts">
            <Button
              variant="ghost"
              size="sm"
              square
              icon="chevron-up"
              label={t('Move {name} up', { name: row.name })}
              data-act="up"
              disabled={i === 0}
              onclick={() => move(i, -1)}
            />
            <Button
              variant="ghost"
              size="sm"
              square
              icon="chevron-down"
              label={t('Move {name} down', { name: row.name })}
              data-act="down"
              disabled={i === visible.length - 1}
              onclick={() => move(i, 1)}
            />
            <Button
              variant="ghost"
              size="sm"
              square
              icon="edit"
              label={t('Rename {name}', { name: row.name })}
              tooltip={t('Rename')}
              data-act="rename"
              onclick={() => startRename(row.name)}
            />
            <Button
              variant="ghost"
              size="sm"
              square
              icon={inUse(row) ? 'eye-off' : 'trash'}
              label={t(inUse(row) ? 'Hide {name}' : 'Remove {name}', { name: row.name })}
              tooltip={t(inUse(row) ? 'Hide. Past entries keep it.' : 'Remove')}
              data-act="hide"
              disabled={visible.length === 1}
              onclick={() => hide(row, i)}
            />
          </span>
        {/if}
      </li>
    {/each}
  </ul>

  {#if hidden.length}
    <div>
      <Button
        variant="ghost"
        size="sm"
        icon={showHidden ? 'chevron-up' : 'chevron-down'}
        aria-expanded={showHidden}
        onclick={() => (showHidden = !showHidden)}>{t(showHidden ? 'Hidden ({n})' : 'Show hidden ({n})', { n: hidden.length })}</Button
      >
    </div>
    {#if showHidden}
      <ul class="rows" aria-label={t('Hidden shifts')}>
        {#each hidden as row (row.name)}
          <li class="off">
            <span class="name" title={row.name}>{row.name}</span>
            <span class="uses">{tn(row.uses, '1 entry', '{n} entries')}</span>
            <Button variant="ghost" size="sm" icon="eye" label={t('Show {name} in the list', { name: row.name })} onclick={() => unhide(row.name)}>{t('Show')}</Button>
          </li>
        {/each}
      </ul>
    {/if}
  {/if}
  <div class="sr-only" aria-live="polite">{said}</div>
</div>

<style>
  .shifts {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .title {
    font-weight: 650;
  }
  .rows {
    position: relative; /* the rows' offsetTop counts from here */
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .rows li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    min-height: 38px;
    font-size: var(--fs-sm);
  }
  .rows li + li {
    border-top: 1px solid var(--divider);
  }
  .rows .held {
    border-radius: var(--radius-sm);
    background: var(--row-hover);
  }
  .rows.dragging,
  .rows.dragging .grip {
    cursor: grabbing;
  }
  .rows .off {
    color: var(--text-muted);
  }
  .grip {
    display: grid;
    place-items: center;
    width: 20px;
    height: 30px;
    color: var(--text-muted);
    cursor: grab;
    touch-action: none;
  }
  .grip:hover {
    color: var(--text);
  }
  .name {
    flex: 0 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .acts {
    display: flex;
    flex: none;
    margin-left: auto;
  }
  .rows li:not(:has(.edit)) {
    flex-wrap: nowrap;
  }
  .edit {
    display: flex;
    flex: 1 1 100%;
    align-items: center;
    gap: 8px;
  }
  .edit > :global(:first-child) {
    flex: 1;
    min-width: 0;
  }
  .uses {
    flex: none;
    margin-left: auto;
    color: var(--text-muted);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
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
  .error {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 0;
    font-size: var(--fs-xs);
    line-height: 1.4;
    color: var(--danger-text);
  }
</style>
