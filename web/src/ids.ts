/** Fresh ids and byte text, one way. No React and no imports, so workers use them too. */

/** A fresh random id: a UUID where the browser has one (a secure page), else time and randomness. */
export function randomId(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  } catch { /* an insecure page can refuse randomUUID: the fallback below is unique enough for an id */ }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

/** Bytes as lowercase hex, two characters a byte: what every digest and token here is written as. */
export function hex(bytes: ArrayBuffer | ArrayBufferView): string {
  const view = ArrayBuffer.isView(bytes) ? new Uint8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength) : new Uint8Array(bytes);
  return Array.from(view, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

/** The key for an ordered pair of songs, "3>9": the first plays into the second. */
export const pairKey = (from: number | string, into: number | string): string => `${from}>${into}`;
