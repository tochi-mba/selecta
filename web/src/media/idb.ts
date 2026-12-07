/** The IndexedDB promise wrappers the media and Cloud stores share (store.ts, derived.ts,
 * artStore.ts, importJournal.ts, and Cloud's upload journal, offline cache and tonal profiles). */

/** Opens a database, making each named object store on upgrade when it is missing (with its key
 * options, if any). Null when this browser has no IndexedDB, refuses it, or another tab blocks the
 * upgrade: every caller then works without its cache. */
export function openDatabase(name: string, version: number, stores: Record<string, IDBObjectStoreParameters | undefined>): Promise<IDBDatabase | null> {
  try {
    if (typeof indexedDB === 'undefined' || !indexedDB) return Promise.resolve(null);
    const opening = indexedDB.open(name, version);
    opening.onupgradeneeded = () => {
      const made = opening.result;
      for (const [store, options] of Object.entries(stores)) {
        if (!made.objectStoreNames.contains(store)) made.createObjectStore(store, options);
      }
    };
    return new Promise((resolve) => {
      opening.onsuccess = () => resolve(opening.result);
      opening.onerror = () => resolve(null);
      opening.onblocked = () => resolve(null);
    });
  } catch {
    return Promise.resolve(null);
  }
}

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
