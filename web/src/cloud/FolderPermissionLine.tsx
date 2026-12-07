import { useState } from 'react';
import { Icon } from '../ui/Icon';
import { IconButton } from '../ui/primitives';
import { allowFolder, useMusicFolders } from './folderWatch';

/** cloud.music_folders (T-20261125-1343): when the browser stops letting SelectaDJ read a watched
 * folder (Chrome asks again in a new session unless Allow on every visit was chosen), its new songs
 * stop arriving. The Library's folder card opens by itself then, but nobody on another page knew,
 * so every page says it once, with Allow as the one next step. Hidden until the set changes. */
export function folderPermissionWords(names: readonly string[]): string {
  const what = names.length === 1 ? names[0] : `${names.length} of your music folders`;
  return `SelectaDJ stopped checking ${what} for new songs because the browser wants your permission again. Songs already added still play.`;
}

export function FolderPermissionLine({ workspaceId }: { workspaceId: string }) {
  const watch = useMusicFolders(workspaceId);
  const waiting = (watch.rows ?? []).filter((row) => row.state === 'permission' && row.handle);
  const key = waiting.map((row) => row.id).join(',');
  const [hiddenFor, setHiddenFor] = useState<string | null>(null);
  const [refused, setRefused] = useState(false);
  if (!waiting.length || hiddenFor === key) return null;
  const first = waiting[0];
  return (
    <div className="banner" data-tone="warn" role="note">
      <Icon name="folder" size="toolbar" />
      <p>{folderPermissionWords(waiting.map((row) => row.name))}{refused && <span role="alert"> The browser did not allow it.</span>}</p>
      <button type="button" className="primary" onClick={() => { void allowFolder(first.id).then((ok) => setRefused(!ok)); }}>{`Allow ${first.name}`}</button>
      <IconButton icon="close" label="Hide this notice" onClick={() => setHiddenFor(key)} />
    </div>
  );
}
