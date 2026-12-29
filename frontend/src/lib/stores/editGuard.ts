type Guard = () => Promise<boolean> | boolean;

const guards = new Set<Guard>();
const closeGuards = new Set<Guard>();

/** Register a function that commits an open inline edit; it resolves false
 *  when the edit could not be saved (the edit stays open). */
export function registerEditGuard(fn: Guard): () => void {
  guards.add(fn);
  return () => guards.delete(fn);
}

/** Commit open edits before leaving the month / opening a modal / closing.
 *  false → abandon the action. */
export const commitEdits = (): Promise<boolean> => all(guards);

/** Register a function that settles what closing Weleho would lose, asking
 *  when it has to; it resolves false when the app must stay open. Unlike an
 *  edit guard it doesn't run on navigation. */
export function registerCloseGuard(fn: Guard): () => void {
  closeGuards.add(fn);
  return () => closeGuards.delete(fn);
}

/** false → keep the app open. */
export const settleBeforeClose = (): Promise<boolean> => all(closeGuards);

async function all(fns: Set<Guard>): Promise<boolean> {
  for (const fn of [...fns]) {
    try {
      if (!(await fn())) return false;
    } catch (err) {
      console.error('edit guard failed', err);
      return false;
    }
  }
  return true;
}
