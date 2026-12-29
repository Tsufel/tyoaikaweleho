<script lang="ts">
  import { onMount } from 'svelte';
  import type { AbsenceRow } from '../../lib/api/types';
  import { t } from '../../lib/i18n';
  import { askYesNo } from '../../lib/stores/confirm';
  import Button from '../../lib/ui/Button.svelte';
  import Modal from '../../lib/ui/Modal.svelte';
  import { deleteAbsence, loadAbsences } from './timeOffFlow';
  import TimeOffForm from './TimeOffForm.svelte';

  /** One time off, from its row in the sheet or in the month list. */
  let { row, onclose }: { row: AbsenceRow; onclose: (done: 'saved' | 'deleted' | null) => void } = $props();

  onMount(() => void loadAbsences()); // the others, for the overlap check

  let form = $state<ReturnType<typeof TimeOffForm>>();
  let saving = $state(false);
  let deleting = $state(false);
  let asking = false;

  async function dismiss() {
    if (saving || deleting || asking) return;
    if (form?.changed()) {
      asking = true;
      try {
        const discard = await askYesNo(t('Discard changes?'), t('What you changed in this time off will be lost.'), {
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

  async function remove() {
    if (saving || deleting) return;
    deleting = true;
    try {
      if (await deleteAbsence(row)) onclose('deleted');
    } finally {
      deleting = false;
    }
  }
</script>

<Modal title={t('Edit time off')} onclose={dismiss} closeButton initialFocus="#time-off-edit-from">
  <TimeOffForm bind:this={form} id="time-off-edit" {row} bind:saving onsaved={() => onclose('saved')} />
  {#snippet footer()}
    <span class="delete"><Button variant="ghost" icon="trash" loading={deleting} disabled={saving} onclick={remove}>{t('Delete')}</Button></span>
    <Button variant="secondary" disabled={saving || deleting} onclick={dismiss}>{t('Cancel')}</Button>
    <Button variant="primary" glow icon="check" type="submit" form="time-off-edit" loading={saving} disabled={deleting}>{t('Save')}</Button>
  {/snippet}
</Modal>

<style>
  .delete {
    margin-right: auto;
  }
</style>
