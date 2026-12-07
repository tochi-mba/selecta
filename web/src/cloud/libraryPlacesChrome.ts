import { createElement, useMemo } from 'react';
import type { Request } from '../api';
import { navigate } from '../router';
import type { LibraryPlacesChrome, RemovedFromCloud } from '../views/LibraryPlaces';
import { forgetCloudLibraryAssets, LIBRARY_CHANGED_EVENT } from './cloudLibraryMedia';
import { CATALOGUE_CHANGED_EVENT } from './deviceMusicRequest';
import { groupingFor } from './songVersions';
import { downloadOriginal, StoredExports } from './StoredExports';
import { libraryUploadSongs, songUploadActions } from './uploadEntry';
import type { MediaStore } from '../media/store';

/** library.places in CloudShell: the Library's places chrome, and removing songs from the cloud
 * library (`POST /api/assets/remove`, catalogue ids only: no path, file or audio leaves). */

// the server's limit on one removal (routes/cloud_assets.py MAX_REMOVE)
const MOST_EACH_TIME = 200;

/** Remove songs from the cloud library: every version's copies go, so a grouped song is gone
 * from there whole. When `dropUnbacked` is true, songs left with no copy anywhere are also
 * soft-deleted from the catalogue in the same transaction. */
export async function removeFromCloud(
  cloud: Request,
  workspaceId: string,
  songIds: readonly number[],
  options?: { dropUnbacked?: boolean },
): Promise<RemovedFromCloud> {
  const grouping = groupingFor(workspaceId);
  const files = [...new Set(songIds.flatMap((id) => grouping.versionsOf(id)))];
  const dropUnbacked = options?.dropUnbacked === true;
  const answers: RemovedFromCloud[] = [];
  for (let start = 0; start < files.length; start += MOST_EACH_TIME) {
    answers.push(await cloud<RemovedFromCloud>('/assets/remove', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        song_ids: files.slice(start, start + MOST_EACH_TIME),
        ...(dropUnbacked ? { drop_unbacked: true } : {}),
      }),
    }));
  }
  const byFile = new Map(answers.flatMap((answer) => answer.songs).map((song) => [song.id, song]));
  const songs = songIds.map((id) => {
    const found = grouping.versionsOf(id).map((file) => byFile.get(file)).filter((song) => song?.found);
    return found.length
      ? {
        id,
        found: true,
        removed: found.reduce((sum, song) => sum + (song?.removed ?? 0), 0),
        left_nowhere: found.every((song) => song?.left_nowhere),
        ...(dropUnbacked ? { removed_from_library: found.every((song) => song?.removed_from_library) } : {}),
      }
      : { id, found: false };
  });
  // the uploads and the catalogue are read again, here and by the Library
  forgetCloudLibraryAssets(workspaceId);
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(CATALOGUE_CHANGED_EVENT));
    window.dispatchEvent(new Event(LIBRARY_CHANGED_EVENT));
  }
  return { songs, bytes_released: answers.reduce((sum, answer) => sum + answer.bytes_released, 0) };
}

/** The chrome the Library reads, or null when library.places is off for this account. */
export function useLibraryPlaces({ on, cloud, workspaceId, accountId, canUpload, offline, otherDevices, fromDevice, downloads = false }: {
  /** library.places, with stored media readable and a cloud library to show */
  on: boolean;
  /** cloud.library_downloads: Download original on a cloud song, and the finished mix files */
  downloads?: boolean;
  cloud: Request;
  workspaceId: string;
  accountId: string;
  canUpload: boolean;
  offline: boolean;
  otherDevices: boolean;
  /** cloud.move_to_cloud: what a song's details need to upload it from this device (full /api
   * paths, as ConnectMusic's request), or null */
  fromDevice?: { request: Request; openStore: () => Promise<MediaStore> } | null;
}): LibraryPlacesChrome | null {
  const media = fromDevice?.request;
  const openStore = fromDevice?.openStore;
  return useMemo(() => (on ? {
    accountId, otherDevices, canUpload, offline,
    removeFromCloud: (songIds: readonly number[], options?: { dropUnbacked?: boolean }) => removeFromCloud(cloud, workspaceId, songIds, options),
    upload: () => navigate('/upload'),
    ...(downloads ? {
      downloadOriginal: (assetId: string) => downloadOriginal(cloud, assetId),
      exports: createElement(StoredExports, { cloud }),
    } : {}),
    ...(media && openStore ? {
      uploadActions: songUploadActions({ request: media, openStore }),
      uploadSongs: libraryUploadSongs({ request: media, openStore }),
    } : {}),
  } : null), [on, cloud, workspaceId, accountId, canUpload, offline, otherDevices, media, openStore, downloads]);
}
