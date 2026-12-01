import { KeyboardEvent, PointerEvent, ReactNode, RefObject, useEffect, useState } from 'react';
import { FlagId } from '../flags';
import { navigate } from '../router';
import { Action, Menu } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { View } from './shared';

export const INSPECTOR_WIDTH_KEY = 'selecta.inspectorWidth';
export const MIN_INSPECTOR_WIDTH = 320;
export const MAX_INSPECTOR_WIDTH = 520;

export function savedInspectorWidth(): number {
  try {
    const raw = window.localStorage.getItem(INSPECTOR_WIDTH_KEY);
    // nothing saved reads as 0 to Number(), which would clamp a first visit to the minimum
    const saved = raw === null || raw.trim() === '' ? Number.NaN : Number(raw);
    return Number.isFinite(saved) ? Math.min(Math.max(saved, MIN_INSPECTOR_WIDTH), MAX_INSPECTOR_WIDTH) : 380;
  } catch {
    return 380;
  }
}

export function useNarrow(width = 1100): boolean {
  const query = `(max-width: ${width}px)`;
  const [narrow, setNarrow] = useState(() => window.matchMedia?.(query).matches ?? false);
  useEffect(() => {
    const list = window.matchMedia?.(query);
    if (!list) return;
    const change = () => setNarrow(list.matches);
    list.addEventListener('change', change);
    return () => list.removeEventListener('change', change);
  }, [query]);
  return narrow;
}

export function MixActions({
  inDraft,
  draftId,
  layout,
  draftPlace,
  waiting,
  ready,
  seams,
  rendering,
  analysisAvailable,
  mixLength,
  mixName,
  naming,
  order,
  firstProblem,
  blocked,
  askLucy,
  undoAction,
  on,
  playDraft,
  prioritize,
  copyDraft,
  renderAll,
  jumpToProblem,
  backToCurrent,
  setView,
  setRenaming,
  setName,
  setNaming,
  setExporting,
  setConfirmDelete,
  setConfirmClear,
  onPlayFromTop,
}: {
  inDraft: boolean;
  draftId: number | null;
  layout: string;
  draftPlace: number | null | undefined;
  waiting: number;
  ready: number;
  seams: number;
  rendering: number;
  analysisAvailable: boolean;
  mixLength: number;
  mixName: string;
  naming: boolean;
  order: string;
  firstProblem: number | null;
  blocked: number;
  askLucy: URLSearchParams;
  undoAction: ReactNode;
  on: (id: FlagId) => boolean;
  playDraft?: (id: number) => Promise<unknown> | unknown;
  prioritize: (want: boolean) => Promise<unknown>;
  copyDraft: () => Promise<unknown>;
  renderAll: () => Promise<unknown>;
  jumpToProblem: () => void;
  backToCurrent: () => void;
  setView: (view: View) => void;
  setRenaming: (open: boolean) => void;
  setName: (name: string) => void;
  setNaming: (open: boolean) => void;
  setExporting: (open: boolean) => void;
  setConfirmDelete: (open: boolean) => void;
  setConfirmClear: (order: string | null) => void;
  onPlayFromTop: () => void;
}) {
  return (
    <>
      {inDraft ? (
        <>
          {layout === 'classic' && <Action className="primary" working="Starting…" run={() => draftId !== null && playDraft?.(draftId)}>Play this mix</Action>}
          {!on('render_line') ? null : draftPlace ? (
            <Action run={() => prioritize(false)}>Take out of line</Action>
          ) : (
            waiting > 0 && (
              <Action title="Renders in the background, right after your current mix" run={() => prioritize(true)}>
                Prioritize
              </Action>
            )
          )}
          <button onClick={() => setRenaming(true)}>Rename</button>
          <Action working="Copying…" run={copyDraft}>Copy</Action>
        </>
      ) : (
        <>
          {layout === 'classic' && (
            <button className="primary" onClick={onPlayFromTop}>
              Play from the top
            </button>
          )}
          {on('drafts') && (
            <button onClick={() => {
              setName(mixName);
              setNaming(!naming);
            }} aria-expanded={naming}>
              Save a copy
            </button>
          )}
        </>
      )}
      {layout === 'classic' && undoAction}
      {firstProblem !== null && on('seam_inspector') && <button onClick={jumpToProblem}><Icon name="warning" /> Jump to first problem</button>}
      {layout === 'classic' ? (
        <Menu title="More mix actions" label={<><Icon name="more" /> More</>}>
          {!inDraft && ready < seams && analysisAvailable && (
            <Action role="menuitem" run={renderAll} disabled={!waiting}>
              {waiting ? 'Render every transition' : rendering ? `Rendering ${ready} of ${seams}…` : blocked ? 'Fix transition timing to continue' : 'Change failed transitions to continue'}
            </Action>
          )}
          {mixLength > 1 && on('export') && <button type="button" role="menuitem" onClick={() => setExporting(true)}>Download audio</button>}
          {on('lucy') && <button type="button" role="menuitem" onClick={() => navigate(`/mixes/lucy?${askLucy.toString()}`)}>Ask Lucy about this mix</button>}
          {inDraft ? (
            <>
              <button type="button" role="menuitem" onClick={backToCurrent}>Back to current mix</button>
              <button type="button" role="menuitem" className="destructive" onClick={() => setConfirmDelete(true)}><Icon name="trash" /> Delete</button>
            </>
          ) : (
            <>
              <button type="button" role="menuitem" onClick={() => setView('Mixes')}>New mix</button>
              <button type="button" role="menuitem" className="destructive" onClick={() => setConfirmClear(order)}>Clear</button>
            </>
          )}
        </Menu>
      ) : (
        <>
          {!inDraft && ready < seams && analysisAvailable && (
            <Action run={renderAll} disabled={!waiting}>
              {waiting ? 'Render every transition' : rendering ? `Rendering ${ready} of ${seams}…` : blocked ? 'Fix transition timing to continue' : 'Change failed transitions to continue'}
            </Action>
          )}
          {mixLength > 1 && on('export') && <button onClick={() => setExporting(true)}>Download audio</button>}
          {on('lucy') && <button type="button" onClick={() => navigate(`/mixes/lucy?${askLucy.toString()}`)}>Ask Lucy about this mix</button>}
          {inDraft ? (
            <>
              <button className="destructive" onClick={() => setConfirmDelete(true)}><Icon name="trash" /> Delete</button>
              <button onClick={backToCurrent}>Back to current mix</button>
            </>
          ) : (
            <>
              <button onClick={() => setView('Mixes')}>New mix</button>
              <button className="destructive" onClick={() => setConfirmClear(order)}>Clear</button>
            </>
          )}
        </>
      )}
    </>
  );
}

export function MixInspectorColumn({
  inspectorRef,
  inspectorWidth,
  isSeam,
  onBeginResize,
  onResizeWithKeys,
  onClose,
  children,
}: {
  inspectorRef: RefObject<HTMLElement | null>;
  inspectorWidth: number;
  isSeam: boolean;
  onBeginResize: (event: PointerEvent<HTMLDivElement>) => void;
  onResizeWithKeys: (event: KeyboardEvent<HTMLDivElement>) => void;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <div className="inspector-column">
      <div
        className="inspector-resize"
        role="separator"
        aria-label="Resize inspector"
        aria-orientation="vertical"
        aria-valuemin={MIN_INSPECTOR_WIDTH}
        aria-valuemax={MAX_INSPECTOR_WIDTH}
        aria-valuenow={inspectorWidth}
        tabIndex={0}
        onPointerDown={onBeginResize}
        onKeyDown={onResizeWithKeys}
      />
      <aside ref={inspectorRef} className="edit-inspector" aria-label={isSeam ? 'This transition' : 'This song'}>
        <div className="inspector-head">
          <h2>{isSeam ? 'Transition' : 'Song'}</h2>
          <button aria-label="Close" title="Close" onClick={onClose}><Icon name="close" /></button>
        </div>
        {children}
      </aside>
    </div>
  );
}
