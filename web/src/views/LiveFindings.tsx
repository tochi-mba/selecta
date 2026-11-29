import { useEffect, useId, useRef, useState } from 'react';
import type { LinkList, SongRow } from '../api';
import { flagOn, useFlag } from '../flags';
import { useApi } from '../requestContext';
import { announce } from '../ui/controls';
import { useMotionOn } from './feelPieces';
import { batchWords, findingLabel, findingWords, FINDINGS_SHOWN, fitFor, mergeFindings, songFinding, type Finding, type SongFinding } from './findings';

/** The live findings list (T-20261126-7a23, flag `library.live_findings`): while a library is
 * analysed, the newest things SelectaDJ really measured, in a short calm list. It keeps ADR-0141's
 * rules: only genuine results, no percentage and no invented progress, nothing takes focus, and
 * with reduced motion (or the feel's motion off) a line simply appears.
 *
 * Screen readers are told politely and seldom: the list is not a live region. One sentence is
 * announced for a whole batch, at most once every `ANNOUNCE_EVERY_MS`, however fast lines arrive.
 * That wait is only for speech; the lines on screen are never held back. */

export const ANNOUNCE_EVERY_MS = 20_000;

export function LiveFindings({ findings }: { findings: readonly Finding[] }) {
  const title = useId();
  const moving = useMotionOn();
  const said = useRef(new Set<string>());
  const waiting = useRef<Finding[]>([]);
  const lastSaid = useRef(-Infinity);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    const fresh = findings.filter((finding) => !said.current.has(finding.key));
    if (!fresh.length) return;
    for (const finding of fresh) said.current.add(finding.key);
    waiting.current = [...fresh, ...waiting.current];
    const tell = () => {
      timer.current = undefined;
      const batch = waiting.current;
      waiting.current = [];
      if (!batch.length) return;
      lastSaid.current = Date.now();
      announce(batchWords(batch));
    };
    const wait = lastSaid.current + ANNOUNCE_EVERY_MS - Date.now();
    if (wait <= 0) tell();
    else if (timer.current === undefined) timer.current = window.setTimeout(tell, wait);
  }, [findings]);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  if (!findings.length) return null;
  return (
    <section className="scan-reveals live-findings" aria-labelledby={title} data-live-findings="">
      <h2 id={title} className="eyebrow">Found in your library so far</h2>
      <ul className="hint">
        {findings.map((finding) => (
          <li key={finding.key} data-finding={finding.kind} data-arrive={moving ? '' : undefined}>
            <b>{findingLabel(finding)}</b> <span dir="auto">{findingWords(finding)}</span>
          </li>
        ))}
      </ul>
      <p className="hint">Each line is something SelectaDJ just measured in your own songs. Nothing has been added to a mix.</p>
    </section>
  );
}

type Discovery = { id?: number; title_a?: string; title_b?: string; status?: string };

/** The newest findings the Selecta server holds, read again whenever its counts change: the songs
 * analysed most recently with their tempo and key, the word connections it returned, and the
 * harmonic matches it kept. A read that fails adds nothing and is not shown as work. */
export function useLibraryFindings(counts: { analysed?: number; lyrics?: number; ready?: number }): readonly Finding[] {
  const { get } = useApi();
  const on = useFlag('library.live_findings');
  const [found, setFound] = useState<readonly Finding[]>([]);
  const seen = useRef(new Set<string>());
  const measured = useRef<SongFinding[]>([]);

  useEffect(() => {
    if (!on) return undefined;
    let live = true;
    const songs = get<SongRow[]>(`/songs?state=ready&order=analysed&limit=${FINDINGS_SHOWN}`)
      .then((rows) => (Array.isArray(rows) ? rows.map(songFinding).filter((one): one is SongFinding => one !== null) : []))
      .catch(() => [] as SongFinding[]);
    // word connections keep their own switch for this page (discover.scan_reveals)
    const links = flagOn('discover.word_links') && flagOn('discover.scan_reveals')
      ? get<LinkList>('/links?limit=6')
        .then((data) => (Array.isArray(data?.links) ? data.links : [])
          .filter((link) => Number.isSafeInteger(link.a) && Number.isSafeInteger(link.b) && link.a !== link.b && !!link.phrase && !!link.title_a && !!link.title_b)
          .map((link): Finding => ({ kind: 'link', key: `link:${link.a}>${link.b}:${link.phrase}`, phrase: link.phrase, from: link.title_a, into: link.title_b })))
        .catch(() => [] as Finding[])
      : Promise.resolve([] as Finding[]);
    const harmonic = flagOn('discover.harmonic')
      ? get<Discovery[]>('/discoveries?limit=3')
        .then((rows) => (Array.isArray(rows) ? rows : [])
          .filter((row) => Number.isSafeInteger(row?.id) && !!row.title_a && !!row.title_b && row.status !== 'rejected')
          .map((row): Finding => ({ kind: 'harmonic', key: `harmonic:${row.id}`, from: row.title_a!, into: row.title_b! })))
        .catch(() => [] as Finding[])
      : Promise.resolve([] as Finding[]);
    void Promise.all([songs, links, harmonic]).then(([songRows, linkRows, harmonicRows]) => {
      if (!live) return;
      // newest first: a song measured since the last read, then a pair it fits with, then the rest
      const fresh: Finding[] = [];
      for (const song of [...songRows].reverse()) {
        if (seen.current.has(song.key)) continue;
        const fit = fitFor(song, measured.current);
        measured.current = [song, ...measured.current.filter((one) => one.songId !== song.songId)].slice(0, 40);
        fresh.unshift(song);
        if (fit && !seen.current.has(fit.key)) fresh.unshift(fit);
      }
      // on a first read with many songs, leave room for a link and a match
      const pairs = [...linkRows, ...harmonicRows].filter((one) => !seen.current.has(one.key));
      const lead = fresh.slice(0, Math.max(FINDINGS_SHOWN - Math.min(pairs.length, 2), 1));
      const added = [...pairs.slice(0, 2), ...lead];
      // everything read counts as seen, shown or not: an older result is never fed in later as new
      for (const one of [...fresh, ...pairs]) seen.current.add(one.key);
      if (!added.length) return;
      setFound((before) => mergeFindings(before, added));
    });
    return () => { live = false; };
  }, [on, counts.analysed, counts.lyrics, counts.ready]);

  return on ? found : [];
}

/** The list for the pages a Selecta server feeds: first run's "Getting your songs ready" and the
 * Workspace's analysis panel. Draws nothing until there is a real finding. */
export function LibraryFindings({ counts }: { counts: { analysed?: number; lyrics?: number; ready?: number } }) {
  return <LiveFindings findings={useLibraryFindings(counts)} />;
}
