import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { onEvent } from '../src/lib/api/events';
import { createMockApi } from '../src/lib/api/mock';

// The mock answers like Python: tests/test_api_parity.py recorded these steps,
// with every result and event, from the real Api and says how to record again.
interface Step {
  name?: string;
  call: string;
  args: unknown[];
  events: unknown[];
  result: unknown;
}
const { now, steps } = JSON.parse(readFileSync('../tests/fixtures/api_parity.json', 'utf8')) as { now: string; steps: Step[] };

type Bag = Record<string, any>;
const isBag = (v: unknown): v is Bag => typeof v === 'object' && v !== null && !Array.isArray(v);

/** "$name.path" is read from the result of the step with that name. */
function resolve(v: unknown, named: Bag): unknown {
  if (typeof v === 'string' && v.startsWith('$')) return v.slice(1).split('.').reduce<any>((o, k) => o[k], named);
  if (Array.isArray(v)) return v.map((x) => resolve(x, named));
  return isBag(v) ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, resolve(x, named)])) : v;
}

/** Ids by first appearance and tokens masked: they differ on each side. */
function plain(v: unknown, ids: Map<unknown, string>, key?: string): unknown {
  if (Array.isArray(v)) return v.map((x) => plain(x, ids, key === 'entry_ids' ? 'id' : undefined));
  if (isBag(v)) return Object.fromEntries(Object.keys(v).sort().map((k) => [k, plain(v[k], ids, k)]));
  if (key === 'id' && !['everywhere', 'list', 'cancel'].includes(v as string)) {
    if (!ids.has(v)) ids.set(v, `#${ids.size}`);
    return ids.get(v);
  }
  return key === 'token' ? 'token' : v;
}

let events: unknown[] = [];
let offs: (() => void)[] = [];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(now) });
  const real = globalThis.setTimeout;
  vi.stubGlobal('setTimeout', (fn: () => void) => real(fn, 0)); // no make-believe latency
  window.history.replaceState(null, '', '/?mock&empty');
  offs = (['data:changed', 'timer:changed'] as const).map((n) => onEvent(n, (p) => events.push([n, p])));
});

afterEach(() => {
  offs.forEach((off) => off());
  vi.unstubAllGlobals();
  vi.useRealTimers();
  window.history.replaceState(null, '', '/');
});

it('answers every recorded step like Python', async () => {
  const api = createMockApi() as unknown as Record<string, (...args: unknown[]) => Promise<unknown>>;
  const named: Bag = {};
  const ids = new Map<unknown, string>();
  expect(steps.length).toBeGreaterThan(100);
  for (const [i, step] of steps.entries()) {
    events = [];
    // through JSON, like what Python sends
    const result = JSON.parse(JSON.stringify(await api[step.call](...(resolve(step.args, named) as unknown[]))));
    if (step.name) named[step.name] = result;
    const got = plain(JSON.parse(JSON.stringify({ events, result })), ids);
    expect(got, `step ${i}: ${step.call} ${JSON.stringify(step.args)}`).toEqual({ events: step.events, result: step.result });
  }
}, 30_000); // 144 calls: slower than the default 5 s on a busy computer
