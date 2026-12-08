/** What went wrong, read from anything a `catch` can receive. No React and no imports, so the
 * workers in dsp/ and media/ use the same helpers as the pages. */

/** The words of a thrown value: an Error's message, a message-shaped object's message, a thrown
 * string itself, and '' for nothing at all, so `errorText(error) || 'fallback'` reads well. */
export function errorText(error: unknown): string {
  if (error instanceof Error) return error.message;
  if (error === null || error === undefined) return '';
  const message = typeof error === 'object' ? (error as { message?: unknown }).message : undefined;
  return typeof message === 'string' ? message : String(error);
}

const named = (error: unknown, name: string) => typeof error === 'object' && error !== null && (error as { name?: unknown }).name === name;

/** Say in the console that `what` failed and the page carried on without it, so a failure that
 * turns into a default is never silent. Work stopped on purpose (an abort) says nothing. */
export function warnFailed(what: string, error: unknown): void {
  if (!isAbort(error)) console.warn(`SelectaDJ: ${what} failed: ${errorText(error)}`);
}

/** True when the work was stopped on purpose (an AbortSignal fired), not when it failed. */
export function isAbort(error: unknown): boolean {
  return named(error, 'AbortError');
}

/** True when the browser refused to store more (the origin's storage is full). */
export function isQuota(error: unknown): boolean {
  return named(error, 'QuotaExceededError');
}
