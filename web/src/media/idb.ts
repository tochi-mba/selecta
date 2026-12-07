/** The two IndexedDB promise wrappers the media stores share (store.ts, derived.ts, artStore.ts). */

/** One request, one promise, no dependency. */
export function settled<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error('IndexedDB request failed'));
  });
}

/** A write is only durable once its transaction commits. A full disk is reported at commit
 * (the transaction aborts with QuotaExceededError), after the request itself has succeeded, so
 * writes wait for this instead of the request. */
export function committed(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error ?? new Error('IndexedDB transaction failed'));
    transaction.onabort = () => reject(transaction.error ?? new Error('IndexedDB transaction aborted'));
  });
}
