/** Who to tell when something changes, one way for every module store. No React and no imports, so
 * the workers in dsp/ and media/ use it too; state/useObservable.ts reads one from a component. */

/** A value that says when it changes, shaped for React's useSyncExternalStore (get + subscribe). */
export interface Observable<T> {
  get: () => T;
  subscribe: (listener: () => void) => () => void;
}

/** The listeners of one store: `subscribe` returns the stop, `emit` tells every listener. */
export type Changes = { subscribe: (listener: () => void) => () => void; emit: () => void; readonly size: number };

export function changes(): Changes {
  const listeners = new Set<() => void>();
  return {
    subscribe(listener) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    emit() {
      // a copy, so a listener that subscribes or stops while being told does not change this round
      for (const listener of [...listeners]) {
        try {
          listener();
        } catch {
          // One broken subscriber must not stop the others hearing the change.
        }
      }
    },
    get size() { return listeners.size; },
  };
}

/** A single value that tells its listeners when it is set to something new. */
export function observable<T>(initial: T): Observable<T> & { set: (next: T) => void } {
  let value = initial;
  const heard = changes();
  return {
    get: () => value,
    set: (next) => {
      if (Object.is(next, value)) return;
      value = next;
      heard.emit();
    },
    subscribe: heard.subscribe,
  };
}
