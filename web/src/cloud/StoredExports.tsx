import { useEffect, useState } from 'react';
import type { Request } from '../api';
import { bytes } from './api';
import { clock } from './hosted/hostedWords';

/** One finished export the account still keeps (GET /api/stored/exports, hosted_export.py). */
export type StoredExport = { id: string; created_at: number; size_bytes: number | null; seconds: number | null; expires_at: number | null; url: string | null };

const day = (epochSeconds: number) => new Date(epochSeconds * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });

/** What one export is, in a line: "1:02:14, 142.0 MB, made 3 Dec 2026, kept until 2 Jan 2027". */
export function exportLine(item: StoredExport): string {
  const parts = [
    item.seconds ? clock(item.seconds) : null,
    item.size_bytes ? bytes(item.size_bytes) : null,
    `made ${day(item.created_at)}`,
    item.expires_at ? `kept until ${day(item.expires_at)}` : null,
  ];
  return parts.filter(Boolean).join(', ');
}

/** cloud.library_downloads: the mix files the cloud studio finished for this account, listed in
 * the Library with a download link each until their plan's retention ends them. The list belongs
 * to stored media, so it stays when the account's cloud studio grant is switched off and nothing
 * already made is out of reach. Nothing is drawn when there are none or the list cannot be read. */
export function StoredExports({ cloud }: { cloud: Request }) {
  const [items, setItems] = useState<StoredExport[] | null>(null);
  useEffect(() => {
    let live = true;
    cloud<{ exports?: StoredExport[] }>('/stored/exports')
      .then((answer) => { if (live) setItems(answer.exports ?? []); })
      .catch(() => { if (live) setItems([]); });
    return () => { live = false; };
  }, [cloud]);
  if (!items?.length) return null;
  return (
    <section className="boxed stack" aria-labelledby="stored-exports-title">
      <h2 id="stored-exports-title">Mix files you made</h2>
      <ul className="stack">
        {items.map((item, index) => (
          <li key={item.id}>
            <span>Mix file {items.length - index}: {exportLine(item)}</span>{' '}
            {item.url
              ? <a href={item.url} download aria-label={`Download mix file ${items.length - index}`}>Download</a>
              : <span className="hint">Its file could not be found.</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** cloud.library_downloads: download the original file of a song in the cloud library, through a
 * short-lived signed link (GET /api/assets/{id}/playback-url?download=true). */
export async function downloadOriginal(cloud: Request, assetId: string): Promise<void> {
  const signed = await cloud<{ url: string }>(`/assets/${encodeURIComponent(assetId)}/playback-url?download=true`);
  const link = document.createElement('a');
  link.href = signed.url;
  link.rel = 'noopener';
  document.body.appendChild(link);
  link.click();
  link.remove();
}
