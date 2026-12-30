<script lang="ts" module>
  // Show in folder reveals the latest export, so only its toast may offer it.
  // Module scope: the toast outlives a remount of this view (Timer ↔ Shifts).
  let exportToast: number | null = null;
</script>

<script lang="ts">
  import { onMount, tick } from 'svelte';
  import wizard from '../../assets/wizard.webp';
  import { api, runFlow } from '../../lib/api';
  import { absenceText, dayOff, workdaysText } from '../../lib/absences';
  import type { AbsenceRow, EntryDraft, EntryRow, MonthData, OverlapRef, SaveUndo, WorkEntry } from '../../lib/api/types';
  import { t, tn, upperFirst } from '../../lib/i18n';
  import { fade, flip, fly, stagger } from '../../lib/motion';
  import { registerCommand, SHORTCUT_LABELS } from '../../lib/shortcuts';
  import { layoutPoint } from '../../lib/zoom';
  import { alert, askYesNo, choose, openSheet, reportError } from '../../lib/stores/confirm';
  import { registerEditGuard } from '../../lib/stores/editGuard';
  import {
    goToCurrentMonth,
    month,
    monthError,
    monthLoading,
    refreshMonth,
    selectedId,
    setViewMonth,
    shiftMonth,
    showEntry,
    viewMonth,
  } from '../../lib/stores/entries';
  import { todayIso } from '../../lib/stores/app';
  import { dlc } from '../../lib/stores/settings';
  import { dismiss, toast } from '../../lib/stores/toasts';
  import { defaultEntryDate, describeEntry, formatHM, formatMoney, fromIsoDate, monthLabel, monthLabelIn } from '../../lib/time';
  import Button from '../../lib/ui/Button.svelte';
  import Icon from '../../lib/ui/Icon.svelte';
  import Menu, { type MenuItem } from '../../lib/ui/Menu.svelte';
  import Spinner from '../../lib/ui/Spinner.svelte';
  import { toastLift } from '../../lib/ui/toastLift';
  import { openOcrImport } from '../ocr/ocrImport';
  import { showImportResult } from './importResult';
  import { installDlc } from '../settings/updateFlow';
  import {
    buildRows,
    decideClose,
    breakTitle,
    duplicateDraft,
    earlyExportMonth,
    EMPTY_HINT,
    emptyText,
    entryAsText,
    filterMonth,
    filterTotalLabel,
    importSummary,
    isFiltering,
    isSameMonth,
    isWeekend,
    dateTitle,
    holidayOn,
    jobsInMonth,
    monthAsText,
    monthSummary,
    moveSelection,
    NO_FILTER,
    overlapText,
    parseEditor,
    rangeExports,
    shortDate,
    summaryText,
    supplementTitle,
    weekTotalText,
    type EditField,
    type EntryFilter,
    savedMessage,
    type SavedEntry,
  } from './entriesLogic';
  import EntryModal from './EntryModal.svelte';
  import { askAboutMissing } from './missingDays';
  import MissingDays from './MissingDays.svelte';
  import MonthPicker from './MonthPicker.svelte';
  import TimeOffEdit from './TimeOffEdit.svelte';
  import TimeOffSheet from './TimeOffSheet.svelte';

  interface Editor {
    id: string;
    field: EditField;
    /** Stored value when the editor first opened (the "unchanged" check). */
    original: string;
    invalid: boolean;
  }

  /** Job chip / search box under the header; the table, totals and keys use the filtered month. */
  let filter = $state<EntryFilter>(NO_FILTER);
  let filterEl = $state<HTMLInputElement>();
  const filtering = $derived(isFiltering(filter));
  const view = $derived($month && filtering ? filterMonth($month, filter) : $month);
  const jobs = $derived.by(() => {
    const j = jobsInMonth($month);
    return filter.job !== null && !j.includes(filter.job) ? [...j, filter.job] : j;
  });

  const rows = $derived(buildRows(view));
  const ids = $derived(view?.entries.map((e) => e.id) ?? []);
  const selected = $derived(view?.entries.find((e) => e.id === $selectedId) ?? null);
  /** The row Tab lands on (roving tabindex): the selection, else the first row. */
  const focusId = $derived(selected ? selected.id : (ids[0] ?? null));
  const label = $derived($month?.label ?? monthLabel($viewMonth.year, $viewMonth.month));
  /** After "in". */
  const labelIn = $derived(monthLabelIn($viewMonth.year, $viewMonth.month));
  const summary = $derived(summaryText(monthSummary(view?.entries ?? [])));
  const today = $derived(fromIsoDate($todayIso)!);

  let editor = $state<Editor | null>(null);
  let editorEl = $state<HTMLInputElement>();
  /** Kept outside `editor` so the input binding never reads a closed editor. */
  let editText = $state('');
  let pending: Promise<boolean> | null = null;
  /** Typed value shown in the cell while its save is in flight. */
  let saving = $state<{ id: string; field: EditField; value: string } | null>(null);

  let tbody = $state<HTMLElement>();
  let importBtn = $state<HTMLButtonElement>();
  let timeOffBtn = $state<HTMLButtonElement>();
  let importOpen = $state(false);
  /** The empty month has an Import button of its own, for the same menu. */
  let emptyImportBtn = $state<HTMLButtonElement>();
  let importAnchor = $state<HTMLButtonElement>();
  let pickerOpen = $state(false);
  let exporting = $state(false);
  let moreExportBtn = $state<HTMLButtonElement>();
  let moreExportOpen = $state(false);
  let importing = $state(false);

  // ── inline edit (v1.3 EntriesTable) ──────────────────────────────

  async function openEditor(id: string, field: EditField, text?: string, original?: string, invalid = false) {
    const e = $month?.entries.find((x) => x.id === id);
    if (!e) return;
    selectedId.set(id);
    editText = text ?? e[field];
    editor = { id, field, original: original ?? e[field], invalid };
    await tick();
    editorEl?.focus();
    editorEl?.select();
  }

  /** Close the editor; true when it is closed (saved, unchanged or reverted). */
  function closeEditor(commit: boolean, strict = false): Promise<boolean> {
    if (pending) return pending;
    if (!editor) return Promise.resolve(true);
    const p = doClose(commit, strict).finally(() => {
      if (pending === p) pending = null;
    });
    pending = p;
    return p;
  }

  async function doClose(commit: boolean, strict: boolean): Promise<boolean> {
    if (!editor) return true;
    const d = decideClose(editor.field, editText, editor.original, commit, strict);
    if (d.action === 'mark-invalid') {
      editor.invalid = true;
      editorEl?.focus();
      editorEl?.select();
      return false;
    }
    const ed = { ...editor, text: editText };
    editor = null;
    if (d.action === 'close') {
      if (d.note) toast(d.note, { tone: 'warning', ms: 4000 });
      return true;
    }
    saving = { id: ed.id, field: ed.field, value: d.value };
    let r;
    try {
      r = await runFlow((c) => api.update_entry_field(ed.id, ed.field, d.value, c));
    } finally {
      saving = null;
    }
    if (r.ok) {
      if (r.status === 'cancelled') {
        await openEditor(ed.id, ed.field, ed.text, ed.original);
        return false;
      }
      await refreshMonth({ select: ed.id, commit: false });
      if (r.status === 'saved' && r.entry && r.token && r.before) offerUndo(r.entry, { token: r.token, before: r.before });
      return true;
    }
    if (r.status === 'error' && r.error.code === 'not_found') {
      await refreshMonth({ commit: false });
      return true;
    }
    if (r.status === 'invalid') {
      // the time is fine, but the shift's break no longer fits in it
      const noFit = r.field === 'break_minutes';
      if (noFit || !strict) {
        toast(noFit ? t('Not saved. {reason}', { reason: r.message }) : t('Invalid time, not saved'), { tone: 'warning', ms: noFit ? 8000 : 4000 });
      }
      if (!strict) return true;
      await openEditor(ed.id, ed.field, ed.text, ed.original, true);
      return false;
    }
    await reportError(r, t('Could not save change'));
    await openEditor(ed.id, ed.field, ed.text, ed.original);
    return false;
  }

  function focusRow(id: string | null) {
    if (!id) return;
    const tr = tbody?.querySelector<HTMLElement>(`tr[data-id="${CSS.escape(id)}"]`);
    tr?.focus({ preventScroll: true });
    tr?.scrollIntoView({ block: 'nearest' });
  }

  async function onEditorKey(e: KeyboardEvent) {
    if (!editor) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      const id = editor.id;
      if (await closeEditor(true, true)) focusRow(id);
    } else if (e.key === 'Tab') {
      e.preventDefault();
      const id = editor.id;
      if (await closeEditor(true)) focusRow(id);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      const id = editor.id;
      await closeEditor(false);
      focusRow(id);
    }
  }

  function onEditorInput() {
    if (editor?.invalid && parseEditor(editor.field, editText) !== null) editor.invalid = false;
  }

  function onEditorBlur() {
    // Deferred: keep the editor when the whole window lost focus (Alt+Tab).
    setTimeout(() => {
      if (!editor || pending) return;
      if (!document.hasFocus()) return;
      if (editorEl && document.activeElement === editorEl) return;
      void closeEditor(true);
    }, 10);
  }

  async function onCellClick(e: MouseEvent, id: string, field: EditField) {
    e.stopPropagation();
    if (editor && editor.id === id && editor.field === field) return;
    if (editor || pending) {
      if (!(await closeEditor(true))) return;
    }
    await openEditor(id, field);
  }

  // ── table selection / keys ───────────────────────────────────────

  function onRowClick(id: string) {
    if (editor && editor.id !== id) void closeEditor(true);
    selectedId.set(id);
  }

  function onRowDblClick(e: MouseEvent, id: string) {
    if ((e.target as HTMLElement).closest('.editable')) return;
    if ($selectedId === id) void editEntry();
  }

  function onRowKey(e: KeyboardEvent, id: string) {
    if (e.key === 'ContextMenu' || (e.key === 'F10' && e.shiftKey)) {
      e.preventDefault();
      void openRowMenu(id, e.currentTarget as HTMLElement, null);
      return;
    }
    let next: string | null = null;
    if (e.key === 'ArrowDown') next = moveSelection(ids, id, 1);
    else if (e.key === 'ArrowUp') next = moveSelection(ids, id, -1);
    else if (e.key === 'Home' && !e.ctrlKey) next = ids[0] ?? null;
    else if (e.key === 'End' && !e.ctrlKey) next = ids[ids.length - 1] ?? null;
    else if (e.key === 'ArrowRight' && !e.ctrlKey) {
      e.preventDefault();
      (e.currentTarget as HTMLElement).querySelector<HTMLElement>('.editable button')?.focus();
      return;
    } else return;
    e.preventDefault();
    selectedId.set(next);
    focusRow(next);
  }

  function onCellKey(e: KeyboardEvent) {
    const btn = e.currentTarget as HTMLElement;
    const tr = btn.closest('tr');
    const all = [...(tr?.querySelectorAll<HTMLElement>('.editable button') ?? [])];
    const i = all.indexOf(btn);
    if (e.key === 'ArrowLeft' && !e.ctrlKey) {
      e.preventDefault();
      e.stopPropagation();
      (i > 0 ? all[i - 1] : tr)?.focus();
    } else if (e.key === 'ArrowRight' && !e.ctrlKey) {
      e.preventDefault();
      e.stopPropagation();
      all[i + 1]?.focus();
    }
  }

  function onWheel() {
    if (editor) void closeEditor(true);
  }

  $effect(() => {
    const id = $selectedId;
    void rows;
    if (!id) return;
    void tick().then(() => tbody?.querySelector(`tr[data-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: 'nearest' }));
  });

  // ── actions ──────────────────────────────────────────────────────

  type SheetProps = { entry: EntryRow | null; defaultDate: string; template?: EntryDraft | null };

  async function addEntryOn(iso: string): Promise<boolean> {
    if (!(await closeEditor(true))) return false;
    const saved = await openSheet<SheetProps, SavedEntry | null>(EntryModal, { entry: null, defaultDate: iso });
    if (saved) await showSaved(saved);
    return !!saved;
  }

  const addEntry = async () => void (await addEntryOn(defaultEntryDate($viewMonth)));

  async function addMissing(iso: string) {
    // the day's button, where the focus would go back to, is gone
    if (await addEntryOn(iso)) focusRow($selectedId);
  }

  async function addTimeOff() {
    if (!(await closeEditor(true))) return;
    const iso = defaultEntryDate($viewMonth);
    const firstDay = dayOff($month?.absences ?? [], iso) ? null : iso;
    await openSheet<{ firstDay: string | null }, null>(TimeOffSheet, { firstDay });
  }

  async function editTimeOff(row: AbsenceRow) {
    if (!(await closeEditor(true))) return;
    const done = await openSheet<{ row: AbsenceRow }, 'saved' | 'deleted' | null>(TimeOffEdit, { row });
    // its row in the list, where the focus would go back to, is gone
    if (done === 'deleted') setTimeout(() => timeOffBtn?.focus(), 0);
  }

  async function showSaved(saved: SavedEntry) {
    await showEntry(saved.entry);
    offerUndo(saved.entry, saved.undo);
  }

  async function editEntry() {
    if (!selected) return;
    if (!(await closeEditor(true))) return;
    const entry = $month?.entries.find((e) => e.id === $selectedId);
    if (!entry) return;
    const saved = await openSheet<SheetProps, SavedEntry | null>(EntryModal, {
      entry,
      defaultDate: entry.date,
    });
    if (saved) await showSaved(saved);
    focusRow($selectedId);
  }

  async function deleteEntry() {
    // a row hidden by the filter is never deleted from the keyboard
    const id = selected?.id;
    if (!id) return;
    if (!(await closeEditor(true))) return;
    const after = moveSelection(ids, id, 1) === id ? moveSelection(ids, id, -1) : moveSelection(ids, id, 1);
    const r = await runFlow((c) => api.delete_entry(id, c));
    if (r.ok) {
      if (r.status !== 'ok' || !r.deleted) return;
      const deleted = r.deleted;
      const description = r.description ?? '';
      await refreshMonth({ select: after === id ? null : after });
      focusRow($selectedId);
      toast(t('Deleted the shift {shift}.', { shift: description }), { action: () => restore(deleted, description), tone: 'info' });
      return;
    }
    if (r.status === 'error' && r.error.code === 'not_found') await refreshMonth();
    await reportError(r, t('Could not delete'));
  }

  /** Ctrl+D: a new shift prefilled from the selected one, on the next free day. */
  async function duplicateEntry() {
    if (!selected) return;
    if (!(await closeEditor(true))) return;
    const template = duplicateDraft(selected, $month?.entries.map((e) => e.date) ?? []);
    const saved = await openSheet<SheetProps, SavedEntry | null>(EntryModal, {
      entry: null,
      defaultDate: template.date,
      template,
    });
    if (saved) await showSaved(saved);
    focusRow($selectedId);
  }

  // ── copy as text / filter / row menu ─────────────────────────────

  async function writeClipboard(text: string): Promise<boolean> {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // the webview may block the async clipboard; the old route still works there
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
      const back = document.activeElement as HTMLElement | null;
      document.body.append(ta);
      ta.select();
      let ok = false;
      try {
        ok = document.execCommand('copy');
      } catch {
        ok = false;
      }
      ta.remove();
      back?.focus({ preventScroll: true });
      return ok;
    }
  }

  async function copyText(text: string, done: string) {
    if (await writeClipboard(text)) toast(done, { tone: 'success', ms: 2500, undo: false });
    else toast(t('Could not copy to the clipboard.'), { tone: 'error', ms: 4000, undo: false });
  }

  function copyEntry() {
    if (selected) void copyText(entryAsText(selected), t('Copied the shift.'));
  }

  function copyMonth() {
    if (!view?.entries.length) return;
    void copyText(monthAsText(view, filter), filtering ? t('Copied the filtered shifts.') : t('Copied {month}.', { month: label }));
  }

  async function focusFilter() {
    if (!$month?.entries.length) return;
    await tick();
    filterEl?.focus();
    filterEl?.select();
  }

  function setJob(job: string) {
    filter = { ...filter, job: filter.job === job ? null : job };
  }

  function clearFilter() {
    filter = NO_FILTER;
    void tick().then(() => focusRow(focusId));
  }

  function onFilterKey(e: KeyboardEvent) {
    if (e.key === 'Escape' && filtering) {
      e.preventDefault();
      e.stopPropagation();
      clearFilter();
    } else if (e.key === 'ArrowDown' && focusId) {
      e.preventDefault();
      selectedId.set(focusId);
      focusRow(focusId);
    }
  }

  /** The overlap mark: go to the shift it overlaps (in this list, else its month). */
  async function jumpToOverlap(ev: MouseEvent, others: OverlapRef[] | undefined) {
    ev.stopPropagation();
    const o = others?.[0];
    if (!o) return;
    if (!(await closeEditor(true))) return;
    if (!ids.includes(o.id)) {
      if ($month?.entries.some((x) => x.id === o.id)) filter = NO_FILTER;
      else {
        const r = await api.get_entry(o.id);
        if (!(r.ok && r.status === 'ok' && r.entry)) return;
        await showEntry(r.entry);
      }
    }
    selectedId.set(o.id);
    await tick();
    focusRow(o.id);
  }

  let rowMenu = $state<{ id: string; anchor: HTMLElement } | null>(null);
  let menuPoint = $state<HTMLElement>();
  let menuAt = $state<{ x: number; y: number } | null>(null);

  const rowMenuItems: MenuItem[] = [
    { id: 'edit', label: t('Edit…'), icon: 'edit', kbd: SHORTCUT_LABELS['entry.edit'] },
    { id: 'duplicate', label: t('Duplicate…'), icon: 'copy', kbd: SHORTCUT_LABELS['entry.duplicate'] },
    { id: 'copy', label: t('Copy shift as text'), icon: 'file', kbd: SHORTCUT_LABELS['entry.copy'] },
    { id: 'copy-month', label: t('Copy month as text'), icon: 'list' },
    { id: 'delete', label: t('Delete'), icon: 'trash', kbd: SHORTCUT_LABELS['entry.delete'], danger: true, separator: true },
  ];

  /** Right-click (at the pointer) or Shift+F10 / the menu key (at the row). */
  async function openRowMenu(id: string, tr: HTMLElement, at: { x: number; y: number } | null) {
    if (editor && !(await closeEditor(true))) return;
    selectedId.set(id);
    menuAt = at;
    await tick();
    rowMenu = { id, anchor: at && menuPoint ? menuPoint : tr };
  }

  function onRowContext(e: MouseEvent, id: string) {
    if ((e.target as HTMLElement).closest('input')) return; // keep the text field's own menu
    e.preventDefault();
    // the point is a fixed element, so layout px under the UI zoom
    void openRowMenu(id, e.currentTarget as HTMLElement, layoutPoint(e.clientX, e.clientY));
  }

  function onRowMenuPick(action: string) {
    if (action === 'edit') void editEntry();
    else if (action === 'duplicate') void duplicateEntry();
    else if (action === 'copy') copyEntry();
    else if (action === 'copy-month') copyMonth();
    else if (action === 'delete') void deleteEntry();
  }

  /** Menu closes before it runs the pick, so a sheet opened by it still gets focus. */
  function closeRowMenu() {
    const id = rowMenu?.id ?? null;
    rowMenu = null;
    menuAt = null;
    focusRow(id);
  }

  async function restore(entry: WorkEntry, description: string): Promise<void> {
    const r = await api.restore_entry(entry);
    if (r.ok && r.status === 'saved' && r.entry) {
      await showEntry(r.entry);
      toast(t('Restored the shift {shift}.', { shift: description }), { tone: 'success', ms: 4000 });
      return;
    }
    await reportError(r, t('Could not restore'));
    if (r.status === 'error' && r.error.code === 'internal') return;
    toast(t('Could not restore the shift {shift}.', { shift: description }), {
      action: () => restore(entry, description),
      label: t('Retry'),
      tone: 'error',
    });
  }

  /** After a save: a toast whose Undo (or Ctrl+Z) takes the save back. */
  function offerUndo(entry: EntryRow, undo: SaveUndo | null) {
    if (!undo) return;
    const added = undo.before === null;
    toast(savedMessage(entry, added), { action: () => undoSave(entry, undo), tone: added ? 'success' : 'info' });
  }

  /** Undo an add (delete it) or an edit (put the old shift back), but only
   *  while the shift is still exactly as that save left it. */
  async function undoSave(entry: EntryRow, undo: SaveUndo): Promise<void> {
    if (!(await closeEditor(true))) return;
    const r =
      undo.before === null
        ? await api.delete_entry(entry.id, [{ kind: 'delete_entry', choice: 'delete', token: undo.token }])
        : await api.revert_entry(undo.before, undo.token);
    if (r.ok && (r.status === 'ok' || r.status === 'saved')) {
      const restored = 'entry' in r ? r.entry : undefined;
      if (restored) await showEntry(restored);
      else await refreshMonth({ select: $selectedId === entry.id ? null : $selectedId });
      const text =
        undo.before === null
          ? t('Removed the shift {shift}.', { shift: describeEntry(entry) })
          : t('Undid the change to the shift {shift}.', { shift: describeEntry(restored ?? entry) });
      toast(text, { tone: 'success', ms: 4000 });
      return;
    }
    if (r.status === 'error' && r.error.code === 'stale') {
      toast(t('That shift was changed again since, so it was not undone.'), { tone: 'warning', ms: 6000 });
      return;
    }
    if (r.status === 'error' && r.error.code === 'not_found') {
      await refreshMonth({ commit: false });
      toast(t('That shift no longer exists, so there was nothing to undo.'), { tone: 'warning', ms: 6000 });
      return;
    }
    await reportError(r, t('Could not undo'));
    if (r.status === 'error' && r.error.code === 'internal') return;
    toast(t('Could not undo the change.'), { action: () => undoSave(entry, undo), label: t('Retry'), tone: 'error' });
  }

  async function exportMonth() {
    if (exporting) return;
    if (!(await closeEditor(true))) return;
    exporting = true;
    try {
      const target = await pickExportMonth();
      if (!target) return;
      if (!(await askAboutMissing(target.data))) {
        await setViewMonth(target.year, target.month);
        return;
      }
      await showExport(await api.export_month(target.year, target.month));
    } finally {
      exporting = false;
    }
  }

  async function showExport(r: Awaited<ReturnType<typeof api.export_month>>) {
    if (r.ok) {
      if (r.status === 'saved' && r.path) {
        if (exportToast !== null) dismiss(exportToast);
        // after the path, `message` names the dates whose times couldn't be read
        const text = r.message ?? t('Saved to:\n{path}', { path: r.path });
        exportToast = toast(text, {
          tone: 'success',
          ms: text.includes('\n\n') ? 20000 : 10000,
          action: revealExport,
          label: t('Show in folder'),
          undo: false,
        });
      }
    } else if (r.status === 'error' && r.error.code === 'file_locked') {
      toast(r.error.message, { tone: 'error', ms: 12000 });
    } else {
      await reportError(r, t('Export failed'));
    }
  }

  // more exports: a date range as CSV or one Simple sheet (api.export_range)
  const moreExports = $derived(rangeExports({ year: $viewMonth.year, month: $viewMonth.month }));

  async function onMoreExportPick(id: string) {
    const pick = moreExports.find((x) => x.id === id);
    if (!pick || exporting) return;
    if (!(await closeEditor(true))) return;
    exporting = true;
    try {
      await showExport(await api.export_range(pick.start, pick.end, pick.kind));
    } finally {
      exporting = false;
    }
  }

  /** The month to export, or null when the user backed out. Early in a
   * month (1st–5th) on the current month, last month is offered first —
   * that's the timesheet usually due then. An empty month asks first.
   * `data` is the month's shifts, null when there are none or they can't be read. */
  async function pickExportMonth(): Promise<{ year: number; month: number; data: MonthData | null } | null> {
    const view = { year: $viewMonth.year, month: $viewMonth.month };
    const prev = earlyExportMonth(view, new Date());
    if (prev) {
      const pr = await api.list_month(prev.year, prev.month);
      const data = pr.ok && pr.status === 'ok' ? pr.data : null;
      const prevCount = data?.entries.length ?? 0;
      if (prevCount > 0) {
        const prevLabel = monthLabel(prev.year, prev.month);
        const c = await choose({
          title: t('Export which month?'),
          message: t("It's the start of {month}, so the timesheet due is probably {previous}'s ({shifts}).", {
            month: upperFirst(label),
            previous: prevLabel,
            shifts: tn(prevCount, '1 shift', '{n} shifts'),
          }),
          options: [
            { id: 'prev', label: t('Export {month}', { month: prevLabel }), variant: 'primary' },
            { id: 'current', label: t('{month} so far', { month: upperFirst(label) }), variant: 'neutral' },
            { id: 'cancel', label: t('Cancel'), variant: 'neutral' },
          ],
          default: 'prev',
          cancel: 'cancel',
          icon: 'question',
        });
        if (c === 'prev') return { ...prev, data };
        if (c !== 'current') return null;
      }
    }
    const shown = $month && $month.year === view.year && $month.month === view.month ? $month : null;
    if (shown && shown.entries.length === 0) {
      const ok = await askYesNo(
        t('Nothing to export'),
        t('No shifts in {month}. Export an empty timesheet anyway?', { month: monthLabelIn(view.year, view.month) }),
        { yes: t('Export empty'), no: t('Cancel'), default: 'no' },
      );
      if (!ok) return null;
    }
    return { ...view, data: shown?.entries.length ? shown : null };
  }

  async function revealExport() {
    const r = await api.reveal_export();
    if (!r.ok) await reportError(r, t('Could not open the folder'));
  }

  function toggleImport(from: HTMLButtonElement | undefined) {
    importOpen = !(importOpen && importAnchor === from);
    importAnchor = from;
  }

  async function importExcel() {
    if (importing) return;
    if (!(await closeEditor(true))) return;
    importing = true;
    try {
      const r = await api.import_excel();
      if (r.status === 'cancelled') return;
      if (!r.ok) {
        await reportError(r, t('Import failed'));
        return;
      }
      await refreshMonth();
      await showImportResult(r, importSummary(r), r.errors.length || r.notes.length ? 'warning' : 'success');
    } finally {
      importing = false;
    }
  }

  async function importOcr() {
    if (!(await closeEditor(true))) return;
    if ($dlc.state === 'incompatible' && $dlc.built_in) {
      // run from source: nothing to update from here, so say what's wrong
      await alert(t('Image OCR needs an update'), $dlc.message ?? '', 'warning');
      return;
    }
    if ($dlc.state === 'incompatible') {
      // e.g. a v1.x DLC carried over from the old app: offer the update here
      // rather than hiding the item and leaving the fix in Settings
      const update = await askYesNo(
        t('Image OCR needs an update'),
        $dlc.version
          ? t("The installed Image OCR DLC (v{version}) doesn't work with this version of the app.\n\nUpdate it now?", {
              version: $dlc.version,
            })
          : t("The installed Image OCR DLC doesn't work with this version of the app.\n\nUpdate it now?"),
        { icon: 'warning', yes: t('Update') },
      );
      if (!update || !(await installDlc('update'))?.ocr_available) return;
    }
    await openOcrImport();
  }

  const importItems = $derived<MenuItem[]>([
    { id: 'excel', label: t('From Excel…'), icon: 'file' },
    ...($dlc.ocr_available || $dlc.state === 'incompatible'
      ? [{ id: 'ocr', label: t('From image (OCR)…'), icon: 'image' as const }]
      : []),
  ]);

  function onImportPick(id: string) {
    if (id === 'excel') void importExcel();
    else if (id === 'ocr') void importOcr();
  }

  async function openPicker() {
    if (!(await closeEditor(true))) return;
    pickerOpen = true;
  }

  async function pickMonth(y: number, m: number) {
    pickerOpen = false;
    await setViewMonth(y, m);
  }

  onMount(() => {
    const offs = [
      registerEditGuard(() => closeEditor(true)),
      registerCommand('entry.add', addEntry),
      registerCommand('absence.add', addTimeOff),
      registerCommand('entry.edit', editEntry),
      registerCommand('entry.delete', deleteEntry),
      registerCommand('entry.duplicate', duplicateEntry),
      registerCommand('entry.copy', copyEntry),
      registerCommand('entry.filter', focusFilter),
      registerCommand('export', exportMonth),
      registerCommand('import.menu', () => {
        importAnchor = importBtn;
        importOpen = true;
      }),
      registerCommand('month.prev', () => void shiftMonth(-1)),
      registerCommand('month.next', () => void shiftMonth(1)),
      registerCommand('month.current', () => void goToCurrentMonth()),
    ];
    return () => offs.forEach((f) => f());
  });

  const TIME_FIELDS: EditField[] = ['time_in', 'time_out'];
  const hours = (e: EntryRow) => (e.minutes === null ? '—' : formatHM(e.minutes));
  const cellValue = (e: EntryRow, f: EditField) => (saving && saving.id === e.id && saving.field === f ? saving.value : e[f]);
</script>

<section class="entries glass" aria-labelledby="entries-title">
  <header class="head">
    <div class="title">
      <h2 id="entries-title">{t('Shifts this month')}</h2>
      <button type="button" class="month-btn lg-gel" onclick={openPicker} aria-haspopup="dialog" aria-label={t('{month}, choose month', { month: upperFirst(label) })}>
        <Icon name="calendar" size={15} />
        <span>{upperFirst(label)}</span>
        <Icon name="chevron-down" size={14} />
      </button>
      {#if $monthLoading}
        <span class="loading" transition:fade={{ duration: 150 }}><Spinner size={14} /></span>
      {/if}
    </div>
    <div class="actions">
      <Button
        variant="ghost"
        icon="download"
        iconRight="chevron-down"
        bind:el={importBtn}
        loading={importing}
        aria-haspopup="menu"
        aria-expanded={importOpen && importAnchor === importBtn}
        tooltip={{ text: t('Import shifts'), kbd: SHORTCUT_LABELS['import.menu'] }}
        onclick={() => toggleImport(importBtn)}
      >
        {t('Import')}
      </Button>
      <Button variant="secondary" icon="calendar" bind:el={timeOffBtn} aria-haspopup="dialog" tooltip={t('Holidays, sick leave and other days off')} onclick={addTimeOff}>
        {t('Time off')}
      </Button>
      <Button variant="primary" glow icon="plus" tooltip={{ text: t('Add a shift by hand'), kbd: SHORTCUT_LABELS['entry.add'] }} onclick={addEntry}>
        {t('Add entry')}
      </Button>
    </div>
  </header>

  {#if $month?.entries.length}
    <div class="filter-bar" role="search" aria-label={t('Filter shifts')}>
      {#if jobs.length > 1}
        <div class="chips" role="group" aria-label={t('Show one job')}>
          {#each jobs as j (j)}
            <button type="button" class="chip" aria-pressed={filter.job === j} onclick={() => setJob(j)}>{j || t('No job')}</button>
          {/each}
        </div>
      {/if}
      <label class="search">
        <Icon name="search" size={15} />
        <input
          bind:this={filterEl}
          type="search"
          placeholder={t('Filter shifts ({shortcut})', { shortcut: SHORTCUT_LABELS['entry.filter']! })}
          aria-label={t('Filter shifts by job or date')}
          value={filter.text}
          oninput={(e) => (filter = { ...filter, text: e.currentTarget.value })}
          onkeydown={onFilterKey}
        />
      </label>
      {#if filtering}
        <Button variant="ghost" size="sm" icon="x" onclick={clearFilter}>{t('Clear')}</Button>
      {/if}
    </div>
  {/if}

  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="scroller" onwheel={onWheel}>
    {#if $month?.absences?.length && !filtering}
      <ul class="time-off" aria-label={t('Time off in {month}', { month: labelIn })}>
        {#each $month.absences as a (a.id)}
          <li>
            <button type="button" aria-haspopup="dialog" title={a.note || undefined} onclick={() => editTimeOff(a)}>
              <Icon name="calendar" size={15} />
              <span class="off-what">{absenceText(a, false)} · {workdaysText(a.workdays)}</span>
              {#if a.note}<span class="off-note">{a.note}</span>{/if}
              <Icon name="edit" size={14} class="off-edit" />
            </button>
          </li>
        {/each}
      </ul>
    {/if}
    {#if $month && !filtering}
      {#key $month.label}
        <MissingDays month={$month} onadd={addMissing} onhide={() => setTimeout(() => timeOffBtn?.focus(), 0)} />
      {/key}
    {/if}
    {#if $monthError && !$month}
      <div class="state" role="alert" in:fade>
        <Icon name="error" size={28} />
        <p>{$monthError}</p>
        <Button variant="secondary" icon="refresh" onclick={() => refreshMonth()}>{t('Try again')}</Button>
      </div>
    {:else if !$month}
      <div class="state" aria-busy="true"><Spinner size={22} /></div>
    {:else if !$month.entries.length}
      <div class="state empty" in:fly={{ y: 8 }}>
        <span class="empty-wizard" aria-hidden="true">
          <span class="empty-glow"></span>
          <img src={wizard} alt="" width="512" height="512" />
        </span>
        <p>{emptyText(labelIn, isSameMonth($viewMonth, today))}</p>
        <p class="hint">{EMPTY_HINT}</p>
        <div class="empty-actions">
          <Button variant="primary" icon="plus" onclick={addEntry}>{t('Add entry')}</Button>
          <Button variant="secondary" icon="calendar" onclick={addTimeOff}>{t('Add time off')}</Button>
          <Button
            variant="ghost"
            icon="download"
            bind:el={emptyImportBtn}
            loading={importing}
            aria-haspopup="menu"
            aria-expanded={importOpen && importAnchor === emptyImportBtn}
            onclick={() => toggleImport(emptyImportBtn)}
          >
            {t('Import')}
          </Button>
          {#if !isSameMonth($viewMonth, today)}
            <Button variant="ghost" onclick={() => goToCurrentMonth()}>
              {t('Back to {month}', { month: monthLabel(today.getFullYear(), today.getMonth() + 1) })}
            </Button>
          {/if}
        </div>
      </div>
    {:else if !rows.length}
      <div class="state" in:fade>
        <Icon name="search" size={26} />
        <p>{t('No shifts match the filter.')}</p>
        <Button variant="secondary" icon="x" onclick={clearFilter}>{t('Clear filter')}</Button>
      </div>
    {:else}
      <table data-entries-table role="grid" aria-multiselectable="false" aria-label={t('Shifts in {month}', { month: labelIn })} aria-describedby="entries-total">
        <thead>
          <tr>
            <th scope="col" class="c-date">{t('Date')}</th>
            <th scope="col" class="c-job">{t('Job / Shift')}</th>
            <th scope="col" class="c-time">{t('In')}</th>
            <th scope="col" class="c-time">{t('Out')}</th>
            <th scope="col" class="c-hours">{t('Hours')}</th>
          </tr>
        </thead>
        <tbody bind:this={tbody}>
          {#each rows as row (row.key)}
            {@const e = row.kind === 'entry' ? row.entry : null}
            {@const holiday = e ? holidayOn($month, e.date) : null}
            <tr
              data-id={e?.id}
              class={e ? 'entry' : 'week'}
              class:selected={!!e && e.id === $selectedId}
              class:today={!!e && e.date === $todayIso}
              class:weekend={!!e && (isWeekend(e.date) || !!holiday)}
              aria-selected={e ? e.id === $selectedId : undefined}
              tabindex={e ? (e.id === focusId ? 0 : -1) : undefined}
              onclick={() => e && onRowClick(e.id)}
              oncontextmenu={(ev) => e && onRowContext(ev, e.id)}
              ondblclick={(ev) => e && onRowDblClick(ev, e.id)}
              onkeydown={(ev) => e && onRowKey(ev, e.id)}
              animate:flip={{ duration: 260 }}
              in:fly={{ y: 10, duration: 260, delay: stagger(row.index) }}
              out:fade={{ duration: 140 }}
            >
              {#if e}
                <td class="c-date num" title={dateTitle(e.display_date, holiday)}>
                  {#if e.date === $todayIso}<span class="today-dot" aria-hidden="true"></span>{/if}{shortDate(e.date)}{#if e.date === $todayIso}<span class="sr-only">, {t('today')}</span>{/if}{#if holiday}<span
                      class="holiday-mark"
                      aria-hidden="true"></span><span class="sr-only">, {holiday}</span>{/if}{#if e.overlap}<button
                      type="button"
                      class="overlap"
                      tabindex="-1"
                      title={t('{overlap} Click to go there.', { overlap: overlapText(e.overlap_with) })}
                      aria-label={overlapText(e.overlap_with)}
                      onclick={(ev) => jumpToOverlap(ev, e.overlap_with)}><Icon name="warning" size={13} /></button
                    >{/if}{#if e.note}<span class="note-mark" title={e.note} role="img" aria-label={t('Note: {note}', { note: e.note })}><Icon name="note" size={13} /></span>{/if}
                </td>
                <td class="c-job"><span class="job">{e.job_shift || '—'}</span></td>
                {#each TIME_FIELDS as f (f)}
                  <td class="c-time editable" class:editing={editor?.id === e.id && editor.field === f}>
                    {#if editor && editor.id === e.id && editor.field === f}
                      <input
                        bind:this={editorEl}
                        bind:value={editText}
                        class="cell-input num"
                        class:invalid={editor?.invalid}
                        aria-invalid={editor?.invalid || undefined}
                        aria-label="{f === 'time_in' ? t('Time in') : t('Time out')}, {e.display_date}"
                        maxlength={8}
                        spellcheck="false"
                        autocomplete="off"
                        onkeydown={onEditorKey}
                        oninput={onEditorInput}
                        onblur={onEditorBlur}
                        onclick={(ev) => ev.stopPropagation()}
                      />
                    {:else}
                      <button
                        type="button"
                        class="cell-btn num"
                        class:saving={saving?.id === e.id && saving.field === f}
                        tabindex="-1"
                        aria-label={t(f === 'time_in' ? 'Time in {time}, click to edit' : 'Time out {time}, click to edit', {
                          time: e[f] || t('empty'),
                        })}
                        onclick={(ev) => onCellClick(ev, e.id, f)}
                        onkeydown={onCellKey}
                      >
                        {cellValue(e, f) || '—'}{#if f === 'time_out' && e.overnight}<span class="plus1" title={t('Ends the next day')}>+1</span>{/if}
                      </button>
                    {/if}
                  </td>
                {/each}
                <td class="c-hours num">
                  {hours(e)}{#if e.break_minutes}<span class="brk" title={breakTitle(e)} role="img" aria-label={breakTitle(e)}>−{e.break_minutes}</span>{/if}{#if e.supplement}{@const extra = supplementTitle(e, $month?.pay_rate ?? 0)}<span class="brk" title={extra} role="img" aria-label={extra}>+{formatMoney(e.supplement)}</span>{/if}
                </td>
              {:else if row.kind === 'week'}
                <td colspan="5">
                  <span class="week-line">
                    <span class="week-pill num" aria-hidden="true">{t('W{n}', { n: row.week.week })}</span>
                    <span class="week-text num">{weekTotalText(row.week, $viewMonth)}</span>
                  </span>
                </td>
              {/if}
            </tr>
          {/each}
        </tbody>
      </table>
    {/if}
  </div>

  <footer class="foot" use:toastLift>
    <div class="sel-actions">
      <Button
        variant="secondary"
        size="sm"
        icon="edit"
        disabled={!selected}
        tooltip={{ text: t('Edit the selected shift'), kbd: SHORTCUT_LABELS['entry.edit'] }}
        onclick={editEntry}
      >
        {t('Edit')}
      </Button>
      <Button
        variant="danger"
        size="sm"
        icon="trash"
        disabled={!selected}
        tooltip={{ text: t('Delete the selected shift'), kbd: SHORTCUT_LABELS['entry.delete'] }}
        onclick={deleteEntry}
      >
        {t('Delete')}
      </Button>
      <Button
        variant="secondary"
        size="sm"
        icon="copy"
        disabled={!selected}
        tooltip={{ text: t('Duplicate the selected shift'), kbd: SHORTCUT_LABELS['entry.duplicate'] }}
        onclick={duplicateEntry}
      >
        {t('Duplicate')}
      </Button>
    </div>
    <div class="totals">
      <p id="entries-total" class="total num" aria-live="polite">
        <span class="total-label">{filterTotalLabel(filter)}</span>
        <span class="total-hm">{formatHM(view?.total_minutes ?? 0)}</span>
        <span class="total-money">({formatMoney(view?.earnings ?? 0)})</span>
      </p>
      {#if summary}<p class="summary num">{summary}</p>{/if}
    </div>
    <div class="exports">
      <Button
        variant="success"
        size="sm"
        icon="upload"
        loading={exporting}
        tooltip={{ text: t('Export this month to Excel'), kbd: SHORTCUT_LABELS.export }}
        onclick={exportMonth}
      >
        {t('Export to Excel')}
      </Button>
      <Button
        variant="secondary"
        size="sm"
        square
        icon="chevron-up"
        label={t('More exports')}
        bind:el={moreExportBtn}
        disabled={exporting}
        aria-haspopup="menu"
        aria-expanded={moreExportOpen}
        tooltip={t('More exports: CSV, a whole year')}
        onclick={() => (moreExportOpen = !moreExportOpen)}
      />
    </div>
  </footer>
</section>

{#if importOpen}
  <Menu anchor={importAnchor} items={importItems} label={t('Import')} onselect={onImportPick} onclose={() => (importOpen = false)} />
{/if}

{#if moreExportOpen}
  <Menu
    anchor={moreExportBtn}
    items={moreExports.map((x) => ({ id: x.id, label: x.label, icon: x.kind === 'csv' ? 'file' : 'upload' }))}
    label={t('More exports')}
    placement="top-end"
    onselect={(id) => void onMoreExportPick(id)}
    onclose={() => (moreExportOpen = false)}
  />
{/if}

{#if menuAt}
  <span class="menu-point" bind:this={menuPoint} style="left: {menuAt.x}px; top: {menuAt.y}px" aria-hidden="true"></span>
{/if}

{#if rowMenu}
  <!-- a new menu per open: a right-click while the last one fades out must not revive it at the old spot -->
  {#key rowMenu}
    <Menu
      anchor={rowMenu.anchor}
      items={rowMenuItems}
      label={t('Shift actions')}
      placement="bottom-start"
      onselect={onRowMenuPick}
      onclose={closeRowMenu}
    />
  {/key}
{/if}

{#if pickerOpen}
  <MonthPicker year={$viewMonth.year} month={$viewMonth.month} onpick={pickMonth} oncancel={() => (pickerOpen = false)} />
{/if}

<style>
  .entries {
    display: flex;
    flex-direction: column;
    min-height: 0;
    min-width: 0;
    border-radius: var(--radius-xl);
    overflow: hidden;
  }

  .head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px 16px;
    padding: 16px 18px 12px;
  }
  .title {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
    flex-wrap: wrap;
  }
  h2 {
    margin: 0;
    font-size: var(--fs-lg);
    font-weight: 700;
    letter-spacing: -0.015em;
  }
  .month-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 5px 10px 5px 9px;
    border-radius: var(--radius-pill);
    border: 1px solid var(--glass-border);
    background: var(--neutral-fill);
    color: var(--text-muted);
    font: inherit;
    font-size: var(--fs-sm);
    font-weight: 550;
    cursor: pointer;
    transition:
      background var(--dur-fast) var(--ease-out),
      color var(--dur-fast) var(--ease-out),
      transform var(--dur-fast) var(--ease-out),
      box-shadow var(--dur-fast) var(--ease-out);
  }
  .month-btn:hover {
    background: var(--neutral-fill-hover);
    color: var(--text);
    transform: translateY(-1px);
    box-shadow: 0 6px 18px -8px var(--accent-glow);
  }
  .month-btn:active {
    transform: scale(0.97);
  }
  .loading {
    display: inline-flex;
    color: var(--text-muted);
  }
  .actions {
    display: flex;
    gap: 8px;
    margin-left: auto;
  }

  .scroller {
    flex: 1;
    /* The heading and one row: in a low window the table gives way before the footer */
    min-height: 84px;
    overflow: auto;
    overscroll-behavior: contain;
    padding: 0 10px;
    scrollbar-gutter: stable;
  }

  .time-off {
    display: flex;
    flex-direction: column;
    gap: 4px;
    margin: 0 0 8px;
    padding: 3px 0 0;
    list-style: none;
  }
  .time-off button {
    display: flex;
    align-items: center;
    gap: 9px;
    width: 100%;
    min-height: 34px;
    padding: 4px 10px;
    border: 0;
    border-radius: var(--radius-sm);
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    color: var(--text);
    font: inherit;
    font-size: var(--fs-sm);
    text-align: left;
    cursor: pointer;
    transition: background var(--dur-fast) var(--ease-out);
  }
  .time-off button:hover {
    background: color-mix(in srgb, var(--accent) 20%, transparent);
  }
  .time-off button:focus-visible {
    outline: none;
    box-shadow: 0 0 0 3px var(--focus-ring);
  }
  .time-off :global(svg) {
    flex: none;
    color: var(--accent-text);
  }
  .off-what {
    font-weight: 600;
  }
  .off-note {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--text-muted);
  }
  .time-off :global(.off-edit) {
    margin-left: auto;
    opacity: 0;
    transition: opacity var(--dur-fast) var(--ease-out);
  }
  .time-off button:is(:hover, :focus-visible) :global(.off-edit) {
    opacity: 1;
  }

  table {
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: var(--fs-sm);
  }
  thead th {
    position: sticky;
    top: 0;
    z-index: 1;
    padding: 9px 10px;
    text-align: left;
    font-size: var(--fs-xs);
    font-weight: 650;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--text-muted);
    background: var(--glass-fill-strong);
    backdrop-filter: blur(14px);
    -webkit-backdrop-filter: blur(14px);
    border-bottom: 1px solid var(--divider);
  }
  th.c-time,
  th.c-hours,
  td.c-time,
  td.c-hours {
    text-align: center;
  }
  .c-date {
    width: 24%;
    white-space: nowrap;
  }
  .c-time {
    width: 15%;
  }
  .c-hours {
    width: 13%;
  }

  td {
    padding: 0 10px;
    height: 40px;
    border-bottom: 1px solid var(--divider);
  }
  tr.entry {
    cursor: default;
    outline: none;
    transition: background var(--dur-fast) var(--ease-out);
  }
  tr.entry:hover td {
    background: var(--row-hover);
  }
  tr.entry.selected td {
    background: var(--row-selected);
  }
  tr.entry.selected td:first-child {
    box-shadow: inset 3px 0 0 var(--accent);
  }
  tr.entry:focus-visible td {
    box-shadow: inset 0 2px 0 var(--focus-ring), inset 0 -2px 0 var(--focus-ring);
  }
  tr.entry:focus-visible td:first-child {
    box-shadow: inset 2px 0 0 var(--focus-ring), inset 0 2px 0 var(--focus-ring), inset 0 -2px 0 var(--focus-ring);
  }
  tr.entry:focus-visible td:last-child {
    box-shadow: inset -2px 0 0 var(--focus-ring), inset 0 2px 0 var(--focus-ring), inset 0 -2px 0 var(--focus-ring);
  }
  td:first-child {
    border-radius: var(--radius-sm) 0 0 var(--radius-sm);
  }
  td:last-child {
    border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  }
  .c-job .job {
    display: block;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--text);
  }
  .c-hours {
    font-weight: 600;
  }

  td.editable {
    padding: 0 4px;
  }
  .cell-btn {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 3px;
    width: 100%;
    min-height: 30px;
    padding: 0 6px;
    border: 1px solid transparent;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text);
    font: inherit;
    cursor: text;
    transition:
      background var(--dur-fast) var(--ease-out),
      border-color var(--dur-fast) var(--ease-out);
  }
  .cell-btn:hover {
    background: var(--field-bg);
    border-color: var(--field-border);
  }
  .cell-btn:focus-visible {
    outline: none;
    box-shadow: 0 0 0 3px var(--focus-ring);
  }
  .cell-btn.saving {
    color: var(--text-muted);
    animation: pulse 900ms var(--ease-out) infinite alternate;
  }
  @keyframes pulse {
    to {
      opacity: 0.55;
    }
  }
  .brk {
    display: inline-block; /* a supplement goes on a second line whole */
    margin-left: 5px;
    color: var(--text-muted);
    font-size: var(--fs-xs);
    font-weight: 500;
    cursor: help;
  }
  .note-mark {
    display: inline-flex;
    vertical-align: -2px;
    margin-left: 6px;
    padding: 1px;
    color: var(--text-muted);
    cursor: help;
  }
  .overlap {
    display: inline-flex;
    vertical-align: -2px;
    margin-left: 6px;
    padding: 1px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--warning-text);
    cursor: pointer;
  }
  .overlap:hover {
    background: color-mix(in srgb, var(--amber) 16%, transparent);
  }
  tr.entry.weekend td {
    background: color-mix(in srgb, var(--accent) 4%, transparent);
  }
  .today-dot {
    display: inline-block;
    width: 6px;
    height: 6px;
    margin-right: 6px;
    vertical-align: 2px;
    border-radius: 50%;
    background: var(--accent);
    box-shadow: 0 0 6px var(--accent-glow);
  }
  /* Public holiday: a small hollow ring after the date (name in the tooltip) */
  .holiday-mark {
    display: inline-block;
    width: 5px;
    height: 5px;
    margin-left: 6px;
    vertical-align: 2px;
    border-radius: 50%;
    border: 1.5px solid var(--accent);
    opacity: 0.8;
  }
  tr.entry.today .c-date {
    color: var(--accent-text);
    font-weight: 600;
  }
  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
    white-space: nowrap;
  }
  .menu-point {
    position: fixed;
    width: 0;
    height: 0;
    pointer-events: none;
  }
  .filter-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    padding: 0 18px 10px;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .chip {
    padding: 3px 10px;
    border: 1px solid var(--field-border);
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-muted);
    font: inherit;
    font-size: var(--fs-xs);
    cursor: pointer;
    transition:
      background var(--dur-fast) var(--ease-out),
      color var(--dur-fast) var(--ease-out);
  }
  .chip:hover {
    background: var(--neutral-fill-hover);
    color: var(--text);
  }
  .chip[aria-pressed='true'] {
    color: var(--accent-text);
    border-color: color-mix(in srgb, var(--accent) 45%, transparent);
    background: color-mix(in srgb, var(--accent) 14%, transparent);
  }
  .chip:focus-visible,
  .overlap:focus-visible {
    outline: none;
    box-shadow: 0 0 0 3px var(--focus-ring);
  }
  .search {
    display: flex;
    align-items: center;
    gap: 6px;
    flex: 1 1 160px;
    max-width: 260px;
    margin-left: auto;
    padding: 0 10px;
    min-height: 30px;
    border: 1px solid var(--field-border);
    border-radius: var(--radius-pill);
    background: var(--field-bg);
    color: var(--text-muted);
  }
  .search:focus-within {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--focus-ring);
  }
  .search input {
    flex: 1;
    min-width: 0;
    border: 0;
    background: transparent;
    color: var(--text);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
  }
  .empty-actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 8px;
  }
  .totals {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 2px;
    margin-left: auto;
  }
  .summary {
    margin: 0;
    color: var(--text-subtle);
    font-size: var(--fs-xs);
  }
  .plus1 {
    font-size: 0.72em;
    font-weight: 700;
    padding: 1px 4px;
    border-radius: var(--radius-pill);
    color: var(--warning-text);
    background: color-mix(in srgb, var(--amber) 16%, transparent);
    transform: translateY(-4px);
  }
  .cell-input {
    width: 100%;
    min-height: 30px;
    padding: 0 6px;
    text-align: center;
    font: inherit;
    font-family: var(--font-mono);
    color: var(--text);
    background: var(--field-bg);
    border: 1px solid var(--accent);
    border-radius: var(--radius-sm);
    outline: none;
    box-shadow: 0 0 0 3px var(--focus-ring);
    transition:
      border-color var(--dur-fast) var(--ease-out),
      box-shadow var(--dur-fast) var(--ease-out);
  }
  .cell-input.invalid {
    border-color: var(--danger);
    box-shadow: 0 0 0 3px var(--danger-glow);
    color: var(--danger-text);
  }

  tr.week td {
    height: 34px;
    border-bottom: 1px solid var(--divider);
  }
  .week-line {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 10px;
    color: var(--text-muted);
    font-size: var(--fs-xs);
    font-weight: 600;
  }
  .week-pill {
    padding: 2px 8px;
    border-radius: var(--radius-pill);
    color: var(--accent-text);
    background: color-mix(in srgb, var(--accent) 14%, transparent);
    border: 1px solid color-mix(in srgb, var(--accent) 28%, transparent);
  }

  .state {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 12px;
    min-height: 200px;
    padding: 24px;
    text-align: center;
    color: var(--text-muted);
  }
  .state p {
    margin: 0;
    max-width: 34ch;
  }
  /* top of the splash art (bubble + wizard) in a glass-edged frame */
  .empty-wizard {
    position: relative;
    display: block;
    width: 168px;
    aspect-ratio: 1 / 0.68;
  }
  .empty-wizard img {
    position: relative;
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
    object-position: 50% 0;
    border-radius: var(--radius-md);
    border: 1px solid var(--glass-border);
    box-shadow: inset 0 1px 0 var(--glass-highlight), var(--shadow-md);
  }
  .empty-glow {
    position: absolute;
    inset: -28px;
    border-radius: 50%;
    background: radial-gradient(circle, var(--accent-glow), transparent 70%);
    opacity: 0.6;
  }
  .state .hint {
    font-size: var(--fs-sm);
    color: var(--text-subtle);
  }

  .foot {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px 14px;
    padding: 12px 18px 14px;
    border-top: 1px solid var(--divider);
    background: var(--glass-fill);
  }
  .sel-actions {
    display: flex;
    gap: 8px;
  }
  .exports {
    display: flex;
    align-items: center;
    gap: 14px;
  }
  .total {
    margin: 0 0 0 auto;
    display: flex;
    align-items: baseline;
    gap: 6px;
    font-size: var(--fs-md);
  }
  .total-label {
    font-family: var(--font-ui);
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }
  .total-hm {
    font-weight: 700;
  }
  .total-money {
    color: var(--text-muted);
  }

  @media (max-width: 560px) {
    .c-date {
      width: auto;
    }
    .c-job {
      display: none;
    }
    .total {
      margin-left: 0;
      width: 100%;
      order: -1;
    }
  }

  /* Liquid glass: sheen chip (its label is muted, so no clear tint), gel
     press, and a rim under the sticky header */
  :global(:root[data-glass='liquid']) .month-btn {
    background: linear-gradient(180deg, var(--lg-sheen), transparent 60%), var(--neutral-fill);
    box-shadow: inset 0 1px 0 var(--glass-highlight);
  }
  :global(:root[data-glass='liquid']) .month-btn:hover {
    background: linear-gradient(180deg, var(--lg-sheen), transparent 60%), var(--neutral-fill-hover);
    box-shadow: inset 0 1px 0 var(--glass-highlight), 0 6px 18px -8px var(--accent-glow);
  }
  :global(:root[data-glass='liquid']:not([data-motion='reduced'])) .month-btn.lg-gel {
    transition:
      background var(--dur-fast) var(--ease-out),
      color var(--dur-fast) var(--ease-out),
      transform var(--dur-fast) var(--ease-out),
      box-shadow var(--dur-fast) var(--ease-out),
      scale 460ms var(--lg-spring);
  }
  :global(:root[data-glass='liquid']:not([data-motion='reduced'])) .month-btn.lg-gel:active {
    transform: none;
    scale: 1.06 0.94;
    transition-duration: var(--dur-fast), var(--dur-fast), var(--dur-fast), var(--dur-fast), 90ms;
  }
  :global(:root[data-glass='liquid']) thead th {
    box-shadow: inset 0 -1px 0 var(--lg-rim-weak);
  }
</style>
