// Job shift names, for the pickers and Settings → Job shifts. Python compares
// them ignoring case (storage.get_job_shift_list).

/** storage.JOB_SHIFT_MAX */
export const JOB_SHIFT_MAX = 100;

export const sameShift = (a: string, b: string): boolean => a.trim().toLowerCase() === b.trim().toLowerCase();

/** A picker's options: the visible names, plus the entry's own when it's
 *  hidden, so editing an old entry never loses it. `current` is the value
 *  the entry came with, not what is being typed. */
export function withCurrent(options: string[], current: string | null | undefined): string[] {
  const own = (current ?? '').trim();
  return !own || options.some((o) => sameShift(o, own)) ? options : [...options, own];
}

/** The list with one item moved to another place. */
export function moved<T>(list: readonly T[], from: number, to: number): T[] {
  const out = [...list];
  const at = Math.min(out.length - 1, Math.max(0, to));
  out.splice(at, 0, ...out.splice(from, 1));
  return out;
}
