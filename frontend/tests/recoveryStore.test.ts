import { get } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Recovery, TimerState } from '../src/lib/api/types';

const fakeApi = vi.hoisted(() => ({ get_recovery: vi.fn(), bootstrap: vi.fn() }));

vi.mock('../src/lib/api/bridge', () => ({ api: fakeApi, ready: Promise.resolve(), isMock: true }));
vi.mock('../src/lib/stores/entries', () => ({
  showEntry: vi.fn(),
  refreshMonth: vi.fn(),
  setViewMonth: vi.fn(),
}));

const { applyRecoveryResult, offerRecovery, pendingRecovery } = await import('../src/lib/stores/recovery');
const { IDLE_TIMER, timer } = await import('../src/lib/stores/timer');
const { toasts, clearToasts } = await import('../src/lib/stores/toasts');

const rec: Recovery = {
  start_iso: '2026-10-29T09:00:00',
  start_epoch_ms: 0,
  job_shift: 'Support',
  elapsed_minutes: 60,
  over_limit: false,
  suggested_end: '10:00',
  pauses: [],
};
const pending: TimerState = { ...IDLE_TIMER, recovery_pending: true };

describe('offerRecovery', () => {
  beforeEach(() => {
    fakeApi.get_recovery.mockReset();
    fakeApi.bootstrap.mockReset();
    pendingRecovery.set(null);
    clearToasts();
  });

  it('re-reads through get_recovery, never bootstrap', async () => {
    fakeApi.get_recovery.mockResolvedValue({ ok: true, status: 'ok', recovery: rec, timer: pending, data_recovery: null });
    await offerRecovery();
    expect(fakeApi.bootstrap).not.toHaveBeenCalled();
    expect(get(pendingRecovery)).toEqual(rec);
    expect(get(timer).recovery_pending).toBe(true);
    expect(get(toasts)).toHaveLength(0);
  });

  it('shows a data.json repair that happened since bootstrap', async () => {
    fakeApi.get_recovery.mockResolvedValue({
      ok: true,
      status: 'ok',
      recovery: null,
      timer: IDLE_TIMER,
      data_recovery: { source: 'C:\\data\\data.json.bak', damaged_copy: '' },
    });
    await offerRecovery();
    const [t] = get(toasts);
    expect(t.message).toContain('restored from a backup (data.json.bak)');
    expect(t.tone).toBe('warning');
    expect(t.message).toContain('was damaged');
  });

  it('says so when data.json was missing rather than damaged', async () => {
    fakeApi.get_recovery.mockResolvedValue({
      ok: true,
      status: 'ok',
      recovery: null,
      timer: IDLE_TIMER,
      data_recovery: { source: 'C:\\data\\backups\\data-2026-11-05.json', damaged_copy: '', reason: 'missing' },
    });
    await offerRecovery();
    const [t] = get(toasts);
    expect(t.message).toContain('was missing');
    expect(t.message).toContain('(data-2026-11-05.json)');
  });

  it('uses a recovery it is given without asking the backend', async () => {
    await offerRecovery(rec);
    expect(fakeApi.get_recovery).not.toHaveBeenCalled();
    expect(get(pendingRecovery)).toEqual(rec);
  });
});

describe('applyRecoveryResult', () => {
  const saved = { ok: true, status: 'saved', timer: IDLE_TIMER, recovery: null, entry: { id: 'a', break_minutes: 0 } } as const;
  beforeEach(clearToasts);

  it('says when the clocks changed during the shift', async () => {
    await applyRecoveryResult({ ...saved, clock_change: -60 } as never);
    expect(get(toasts)[0].message).toBe(
      'Shift saved. The clocks went back during this shift, so by clock time it is 1 h shorter than it took.',
    );
  });

  it('is quiet about a plain save', async () => {
    await applyRecoveryResult(saved as never);
    expect(get(toasts)).toHaveLength(0);
  });
});
