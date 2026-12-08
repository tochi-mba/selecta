import { useSyncExternalStore } from 'react';
import type { Observable } from '../store';

const NOTHING = () => () => {};
const NO_VALUE = () => null;

/** A store's value, re-rendering when it changes (store.ts). A missing store reads as null, so a
 * surface can be handed nothing while its engine is not built or its flag is off. */
export function useObservable<T>(store: Observable<T> | null | undefined): T | null {
  return useSyncExternalStore(store ? store.subscribe : NOTHING, store ? store.get : NO_VALUE, store ? store.get : NO_VALUE);
}
