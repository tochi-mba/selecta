// `cloud.library_states` (ADR-0421): with it on, each chosen file ends with its own upload outcome
// (Uploads.tsx `perFile`). The Library's own loading, failure and readiness states went with the
// first Library (Wave A, c1c56d7b).

export const LIBRARY_STATES_FLAG = 'cloud.library_states';

// ---------------------------------------------------------------------------------------------
// Per-file upload outcomes (AV-0421-03). The first Uploads page ended every batch with one
// "Upload finished" message, even when some files were refused or failed. Each chosen file now
// ends with exactly one outcome, and the summary counts them.

export type UploadOutcome = 'added' | 'already' | 'skipped' | 'failed' | 'not-started';

export type UploadResult = { name: string; status: string; detail?: string; outcome?: UploadOutcome };

/** The outcome a finished `/complete` answer means. */
export function completeOutcome(status: string): UploadOutcome {
  if (status === 'accepted') return 'added';
  return 'failed';
}

/** Words for a `/complete` status that isn't plain acceptance. */
export function completeStatusWords(status: string) {
  if (status === 'accepted') return 'Upload accepted';
  if (status === 'rejected') return 'Not accepted';
  return 'Needs attention';
}

/** Mark the chosen files that never got an outcome because the batch stopped early. */
export function withUnreached(results: UploadResult[], chosen: string[], reason: string): UploadResult[] {
  const reached = new Map<string, number>();
  for (const result of results) reached.set(result.name, (reached.get(result.name) ?? 0) + 1);
  const missing: UploadResult[] = [];
  for (const name of chosen) {
    const left = reached.get(name) ?? 0;
    if (left > 0) reached.set(name, left - 1);
    else missing.push({ name, status: 'Not uploaded', detail: reason, outcome: 'not-started' });
  }
  return [...results, ...missing];
}

/** One sentence for a whole batch, counting each kind of outcome. */
export function uploadSummary(results: UploadResult[]): { text: string; problem: boolean } {
  const count = (kind: UploadOutcome) => results.filter((result) => result.outcome === kind).length;
  const total = results.length;
  const added = count('added');
  const already = count('already');
  const skipped = count('skipped');
  const failed = count('failed') + count('not-started');
  const files = (value: number) => `${value} ${value === 1 ? 'file' : 'files'}`;
  if (total === 0) return { text: 'Nothing was uploaded.', problem: false };
  if (added === total) return { text: `${total === 1 ? 'Your file was' : `All ${files(total)} were`} added to your library.`, problem: false };
  const parts = [`${added} of ${files(total)} added to your library`];
  if (already) parts.push(`${already} already there`);
  if (skipped) parts.push(`${skipped} skipped`);
  if (failed) parts.push(`${failed} need${failed === 1 ? 's' : ''} attention`);
  const tail = failed ? ' Choose a file that needs attention again to carry on from where it stopped.' : '';
  return { text: `${parts.join(', ')}.${tail}`, problem: failed > 0 };
}
