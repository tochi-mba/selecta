// Sending one piece of a song to storage, saying how far it has got (`cloud.upload_page`).
//
// `sendParts` (uploadParts.ts) sends through whatever `fetch` it is given. The browser's own
// `fetch` cannot say how much of a body has left, so a song of one piece would sit at nothing and
// then jump to done. This is the same request through XMLHttpRequest, which can: the address, the
// method and the body are exactly what `fetch` would send, and the answer is read the same way
// (`ok`). Where XMLHttpRequest is missing it falls back to `fetch`, with no figure in between.

/** How one piece is sent: tests replace it. `onProgress` hears the bytes of this piece sent so far. */
export type Put = (url: string, body: Blob, signal: AbortSignal | undefined, onProgress: (sent: number) => void) => Promise<{ ok: boolean; status: number }>;

const aborted = () => new DOMException('The upload was stopped.', 'AbortError');

export const xhrPut: Put = (url, body, signal, onProgress) => new Promise((resolve, reject) => {
  if (signal?.aborted) { reject(aborted()); return; }
  const request = new XMLHttpRequest();
  const stop = () => request.abort();
  const done = () => signal?.removeEventListener('abort', stop);
  request.open('PUT', url);
  request.upload.onprogress = (event) => onProgress(event.loaded);
  request.onload = () => { done(); resolve({ ok: request.status >= 200 && request.status < 300, status: request.status }); };
  // the same failure `fetch` reports, so it is read as the connection and tried again
  request.onerror = () => { done(); reject(new TypeError('The connection dropped.')); };
  request.ontimeout = () => { done(); reject(new TypeError('The connection dropped.')); };
  request.onabort = () => { done(); reject(aborted()); };
  signal?.addEventListener('abort', stop);
  request.send(body);
});

const fetchPut: Put = async (url, body, signal, onProgress) => {
  const response = await fetch(url, { method: 'PUT', body, ...(signal ? { signal } : {}) });
  if (response.ok) onProgress(body.size);
  return { ok: response.ok, status: response.status };
};

export const browserPut: Put = (url, body, signal, onProgress) => (typeof XMLHttpRequest === 'undefined' ? fetchPut : xhrPut)(url, body, signal, onProgress);

/** A `fetch` for `sendParts` that sends through `put` and reports this song's bytes as they go:
 * `onBytes` hears the bytes sent in this go (pieces that landed plus what is on its way). */
export function progressFetch(put: Put, onBytes: (sent: number) => void): typeof fetch {
  let landed = 0;
  const moving = new Map<number, number>();
  let next = 0;
  const say = () => {
    let sum = landed;
    for (const value of moving.values()) sum += value;
    onBytes(sum);
  };
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    const body = init?.body as Blob;
    const key = next++;
    moving.set(key, 0);
    try {
      const answer = await put(String(input), body, init?.signal ?? undefined, (sent) => { moving.set(key, Math.min(sent, body.size)); say(); });
      moving.delete(key);
      if (answer.ok) landed += body.size;
      say();
      return answer as unknown as Response;
    } catch (problem) {
      moving.delete(key);
      say();
      throw problem;
    }
  }) as typeof fetch;
}
