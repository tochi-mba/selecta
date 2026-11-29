import { ChangeEvent, ReactNode, useEffect, useId, useMemo, useRef, useState } from 'react';
import { LinkIfThere } from '../../shell/PageLink';
import { Icon } from '../../ui/Icon';
import { MANAGE_STORAGE_PATH } from '../OverQuota';
import { AUDIO_ACCEPT, AUDIO_KINDS, canChooseFolder, carriesFiles, filesFromDrop } from './uploadFiles';

// The way to add music (`cloud.upload_page`): choose files, choose a folder, or drop either
// anywhere on the page. It is the first thing on the page; once songs are listed it folds to one
// row so the list sits near the top.

export type Pickers = {
  /** The two hidden file inputs. Drawn once, by the page. */
  inputs: ReactNode;
  openFiles: () => void;
  openFolder: () => void;
  /** Whether this browser can choose a folder at all. */
  folders: boolean;
};

/** The browser's own file and folder pickers, opened by any button on the page. */
export function usePickers(onFiles: (files: File[]) => void, disabled: boolean): Pickers {
  const files = useRef<HTMLInputElement>(null);
  const folder = useRef<HTMLInputElement>(null);
  const folders = useMemo(canChooseFolder, []);
  const chosen = (event: ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(event.target.files ?? []);
    // emptied, so choosing the very same files again is still a change
    event.target.value = '';
    if (picked.length && !disabled) onFiles(picked);
  };
  // each hidden input is opened by a button, so the keyboard reaches it (overhaulBans.test.ts)
  const openFiles = () => { if (!disabled) files.current?.click(); };
  const openFolder = () => { if (!disabled) folder.current?.click(); };
  return {
    folders,
    openFiles,
    openFolder,
    inputs: (
      <>
        <input ref={files} data-pick="files" type="file" hidden tabIndex={-1} aria-hidden="true" multiple accept={AUDIO_ACCEPT} disabled={disabled} onChange={chosen} />
        {folders && <input ref={folder} data-pick="folder" type="file" hidden tabIndex={-1} aria-hidden="true" multiple disabled={disabled} {...{ webkitdirectory: '' }} onChange={chosen} />}
      </>
    ),
  };
}

/** Files dragged anywhere over the page are taken, and never opened by the browser instead.
 * Returns whether a drag is over the page now, for the veil that says so. */
export function usePageDrop(onFiles: (files: File[]) => void, disabled: boolean): boolean {
  const [over, setOver] = useState(false);
  const take = useRef(onFiles);
  take.current = onFiles;
  useEffect(() => {
    // dragenter and dragleave fire for every element crossed: the count says when the page is left
    let depth = 0;
    const enter = (event: DragEvent) => {
      if (!carriesFiles(event.dataTransfer)) return;
      depth += 1;
      if (!disabled) setOver(true);
    };
    const leave = (event: DragEvent) => {
      if (!carriesFiles(event.dataTransfer)) return;
      depth = Math.max(0, depth - 1);
      if (depth === 0) setOver(false);
    };
    const hover = (event: DragEvent) => {
      if (!carriesFiles(event.dataTransfer)) return;
      // taken even while uploads are paused, or the browser opens the file in place of the page
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = disabled ? 'none' : 'copy';
    };
    const dropped = (event: DragEvent) => {
      if (!carriesFiles(event.dataTransfer)) return;
      event.preventDefault();
      depth = 0;
      setOver(false);
      if (disabled) return;
      void filesFromDrop(event.dataTransfer).then((found) => { if (found.length) take.current(found); });
    };
    window.addEventListener('dragenter', enter);
    window.addEventListener('dragleave', leave);
    window.addEventListener('dragover', hover);
    window.addEventListener('drop', dropped);
    return () => {
      window.removeEventListener('dragenter', enter);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('dragover', hover);
      window.removeEventListener('drop', dropped);
    };
  }, [disabled]);
  return over;
}

export function UploadPicker({ pickers, compact, disabled, note, links }: {
  pickers: Pickers;
  /** Songs are already listed: one row, not the whole first screen. */
  compact: boolean;
  /** Why songs cannot be added now, or null. */
  disabled: string | null;
  /** What the last choice left out, in a sentence; empty for nothing. */
  note: string;
  /** The member's own library: the ways out of a full Cloud storage are offered. */
  links: boolean;
}) {
  const titleId = useId();
  const off = Boolean(disabled);
  const { openFiles, openFolder } = pickers;
  const choose = (
    <div className="up-picker-actions">
      <button type="button" className={compact ? undefined : 'primary big'} disabled={off} onClick={openFiles}><Icon name="plus" size="toolbar" />Choose files</button>
      {pickers.folders && <button type="button" className={compact ? undefined : 'big'} disabled={off} onClick={openFolder}><Icon name="folder" size="toolbar" />Choose a folder</button>}
    </div>
  );
  // a phone has nothing to drag from, so it is not told to drop
  const lead = pickers.folders ? 'Drop music anywhere on this page, or choose it from this device.' : 'Choose songs from this device.';
  // songs cannot be added now: the page says why first, and the way out where there is one
  if (disabled && !compact) {
    return (
      <section className="up-picker" data-off="" aria-labelledby={titleId}>
        <span className="up-picker-mark" aria-hidden="true"><Icon name="warning" size="hero" /></span>
        <div className="up-picker-words">
          <h2 id={titleId} className="up-picker-title">Uploads are paused</h2>
          <p className="up-picker-lead" role="status">{disabled}</p>
        </div>
        {links && (
          <div className="up-picker-actions">
            <LinkIfThere to={MANAGE_STORAGE_PATH} className="button">Manage storage</LinkIfThere>
            <LinkIfThere to="/account/billing" className="button primary">See plans</LinkIfThere>
          </div>
        )}
      </section>
    );
  }
  return (
    <section className="up-picker" data-compact={compact ? '' : undefined} data-off={off ? '' : undefined} aria-labelledby={titleId}>
      {!compact && <span className="up-picker-mark" aria-hidden="true"><Icon name="music" size="hero" /></span>}
      <div className="up-picker-words">
        <h2 id={titleId} className={compact ? 'up-title' : 'up-picker-title'}>{compact ? 'Add more songs' : 'Add songs to your cloud library'}</h2>
        {!compact && <p className="up-picker-lead">{lead}</p>}
      </div>
      {choose}
      {!compact && <p className="up-picker-kinds">{AUDIO_KINDS}.{pickers.folders ? ' Anything else in a folder is left out.' : ''}</p>}
      {disabled && <p className="up-picker-off" role="status">{disabled}</p>}
      {note && <p className="up-picker-note" role="status">{note}</p>}
    </section>
  );
}
