import { useEffect, useSyncExternalStore } from 'react';
import type { Request } from '../api';
import { LiveFindings } from '../views/LiveFindings';
import { accountDiscoveriesOn } from './accountDiscoveries';
import { noteAccountMatches, useDeviceFindings } from './findingsFeed';
import { onTonalActivity, tonalActivity } from './tonalActivity';

/** The live findings list where Cloud's first run measures songs (T-20261129-50b5, flag
 * `library.live_findings`): on Make a Mix while this device is still measuring songs (`during`),
 * and on the getting-started finish, which sits after the import, when measuring begins. Connect
 * music draws the same list in the Library and the Workspace.
 *
 * It names what this device measured, the pairs whose keys fit, and up to two harmonic matches the
 * account has found (findingsFeed.ts `noteAccountMatches`, a read that never starts a sweep).
 * Lyric links are left out: word links wait on the lyric licence (discover.word_links). Draws
 * nothing until there is a real finding, and nothing with the flag off. */
export function MeasuringFindings({ workspaceId, cloud, during = false, page = false }: {
  workspaceId: string;
  /** The account's client, for its harmonic matches; without it, only this device's findings. */
  cloud?: Request;
  /** Only while songs are still being measured on this device. */
  during?: boolean;
  /** Below a page of its own (Make a Mix), in the page's frame. */
  page?: boolean;
}) {
  const findings = useDeviceFindings(workspaceId);
  const measuring = useSyncExternalStore(onTonalActivity, tonalActivity, tonalActivity) !== 'idle';
  const shown = !during || measuring;
  useEffect(() => {
    if (shown && cloud && accountDiscoveriesOn()) void noteAccountMatches(workspaceId, (path) => cloud(path));
  }, [shown, workspaceId, cloud]);
  if (!shown || !findings.length) return null;
  return page ? <div className="page measuring-findings"><LiveFindings findings={findings} /></div> : <LiveFindings findings={findings} />;
}
