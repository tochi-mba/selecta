import '@testing-library/jest-dom/vitest';
import { webcrypto } from 'node:crypto';
import { ReadableStream, TransformStream, WritableStream } from 'node:stream/web';
import { cleanup } from '@testing-library/react';
import { afterEach, beforeEach, vi } from 'vitest';
import { setMutationRetryDelays } from '../api';
import { setFlags } from '../flags';

// The vmThreads pool gives each file a fresh jsdom context without Node's Web Crypto or web
// streams, which browsers always have: hand them Node's own, so signing, hashing and streamed
// downloads are tested as they run in a browser.
const browserGlobals = globalThis as unknown as Record<string, unknown>;
if (!(globalThis.crypto as Crypto | undefined)?.subtle) {
  Object.defineProperty(globalThis, 'crypto', { value: webcrypto, configurable: true, writable: true });
}
for (const [name, value] of Object.entries({ ReadableStream, TransformStream, WritableStream })) {
  if (browserGlobals[name] === undefined) browserGlobals[name] = value;
}

// Every test starts as the real app does once `/api/status` has answered with no flags turned
// off: every feature on, and known to be. Work gated on `useFlagHeard` waits until the server
// has said, so leaving flags unheard would quietly stop it asking the server anything. A test
// about the moment before the server answers calls `setFlags(null)` itself.
beforeEach(() => {
  setFlags({});
  // T0094: a change that got no answer is not resent in tests unless a test asks for it, so
  // tests that simulate a stopped server see its failure at once (api.ts, mutationRetryDelays)
  setMutationRetryDelays([]);
});

afterEach(() => {
  cleanup();
  setFlags({});
  vi.unstubAllGlobals();
  // Node-only source audits have no browser storage; DOM tests still clear both stores.
  if (typeof localStorage !== 'undefined') localStorage.clear();
  if (typeof sessionStorage !== 'undefined') sessionStorage.clear();
});
