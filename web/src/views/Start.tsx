import { errorText } from '../errors';
import { flagOn } from '../flags';
import { FormEvent, useEffect, useRef, useState } from 'react';
import { ApiError, FolderCheck, Status } from '../api';
import { useApi } from '../requestContext';
import { Action } from '../ui/controls';
import { Field } from '../ui/primitives';
import { useVisiblePoll } from '../ui/useVisiblePoll';
import { SetupSteps } from './Setup';
import { useKeyboardInset } from '../shell/Shell';
import { words } from '../copy';
import { RollingCount, useFeelOn } from './feelPieces';
import { plainCount, StageRing } from './feelLocal';

/** What to try next, for each reason a folder can't be read. */
const WHAT_TO_TRY: Record<FolderCheck['kind'], string> = {
  ok: '',
  missing: 'Check the address for typos. If it’s on an external drive, plug that in first.',
  invalid: 'Copy the address from File Explorer’s address bar, so it starts with the drive letter.',
  not_a_folder: 'That’s a file. Use the address of the folder it’s in.',
  no_access: 'Windows won’t let SelectaDJ read it. Choose a folder your account can open.',
  already_added: 'There’s nothing more to do for this one. Its songs are already in your library.',
  inside_added: 'Songs in this folder are already being picked up from the one it’s inside.',
  empty: 'Nothing is in there yet. Copy your music into it first, or choose the folder your music is in.',
  no_audio: 'SelectaDJ looked and found no audio files, including in subfolders. Choose the folder your music is in.',
};

/** The kinds of audio file Selecta reads (selecta.library.scan.AUDIO_EXTENSIONS). */
export const SUPPORTED_AUDIO = 'SelectaDJ reads MP3, FLAC, M4A, AAC, OGG, Opus, WAV and AIFF files. Anything else is left where it is.';

/** MI-0141-07: the folder field, Start and anything wrong with the folder are scrolled into the part of
 * the window that can be seen, above an on-screen keyboard: all together when they fit, and otherwise
 * what's wrong, since that is what just changed. */
function keepInView(form: HTMLFormElement | null) {
  const view = window.visualViewport;
  // a pinch zoom shrinks the visual viewport too, and is left alone
  if (view && view.scale > 1.1) return;
  const parts = ['.field input', '.field button', '.field .warn']
    .map((selector) => form?.querySelector<HTMLElement>(selector)?.getBoundingClientRect())
    .filter((box): box is DOMRect => !!box);
  if (parts.length < 2) return;
  const room = 8;
  const top = (view?.offsetTop ?? 0) + room;
  const bottom = (view ? view.offsetTop + view.height : window.innerHeight) - room;
  const first = Math.min(...parts.map((box) => box.top));
  const last = Math.max(...parts.map((box) => box.bottom));
  const alone = parts.length > 2 ? parts[2] : parts[0];
  const anchor = last - first <= bottom - top ? { first, last } : { first: alone.top, last: alone.bottom };
  const by = anchor.last > bottom ? Math.min(anchor.last - bottom, anchor.first - top) : anchor.first < top ? anchor.first - top : 0;
  if (by) window.scrollBy({ top: by, behavior: 'auto' });
}

/** The very first screen: where's your music? Everything else waits on this one answer. A browser's
 * folder picker can't help here, because what it hands back isn't an address the Selecta server can
 * read, so the address is pasted in and checked by the server before anything happens. */
export function Start({ status, onChange }: { status: Status; onChange: () => void }) {
  const { get, post } = useApi();
  const [folder, setFolder] = useState('');
  const [problem, setProblem] = useState('');
  const [advice, setAdvice] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [cannotStop, setCannotStop] = useState(false);
  const pending = useRef(false);
  const { scan } = status;
  const scanning = scan.status === 'running';

  useEffect(() => {
    if (scanning) setCannotStop(false);
  }, [scanning]);
  // The folder keeps being read with the tab hidden. Progress is only asked for while it can be seen.
  useVisiblePoll(onChange, 1000, scanning);

  // MI-0141-07: an on-screen keyboard coming up, or a folder being refused, keeps the field, Start and
  // what's wrong where they can be seen
  const form = useRef<HTMLFormElement>(null);
  useKeyboardInset();
  useEffect(() => {
    let frame = 0;
    const settle = () => {
      window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(() => {
        if (problem || form.current?.contains(document.activeElement)) keepInView(form.current);
      });
    };
    if (problem) settle();
    window.visualViewport?.addEventListener('resize', settle);
    return () => {
      window.visualViewport?.removeEventListener('resize', settle);
      window.cancelAnimationFrame(frame);
    };
  }, [problem]);

  const start = async (event: FormEvent) => {
    event.preventDefault();
    const clean = folder.trim().replace(/^(["'])(.*)\1$/u, '$2').trim();
    if (pending.current || scanning || !clean) return;
    pending.current = true;
    setSubmitting(true);
    setProblem('');
    setAdvice('');
    try {
      let verdict: FolderCheck | null = null;
      try {
        verdict = await get<FolderCheck>(`/folders/check?path=${encodeURIComponent(clean)}`);
      } catch (error) {
        // Older servers may lack preflight. Offline errors and server failures
        // are not permission to skip validation and initiate a scan.
        if (!(error instanceof ApiError && (error.status === 404 || error.status === 405))) throw error;
      }
      if (verdict && !verdict.ok) {
        setProblem(verdict.reason);
        setAdvice(WHAT_TO_TRY[verdict.kind] ?? '');
        return;
      }
      await post('/scan', { folder: clean });
      onChange();
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      pending.current = false;
      setSubmitting(false);
    }
  };

  const stop = async () => {
    try {
      await post('/scan/cancel');
      onChange();
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) setCannotStop(true);
      else throw error;
    }
  };

  const busy = scanning || submitting;
  const feel = useFeelOn();
  const filesKnown = typeof scan.found === 'number' && scan.found > 0;
  return (
    <main className="page start setup" id="main">
      <SetupSteps stage="connect" />
      <h1 className="display">Where’s your music?</h1>
      <p className="lede">
        SelectaDJ reads the folder, sets aside anything that isn’t music, and works out how your songs fit
        together. {words().startAudioStays} Your original files are never moved or changed.
        {flagOn('lyrics.lookup') && ' Adding a folder starts lyric lookup: artist, title, album and duration are sent to LRCLIB to find lyrics.'}
      </p>
      <form ref={form} onSubmit={(event) => void start(event)} className="stack">
        <Field
          label="Music folder"
          help={`${words().startFolderHelp} ${SUPPORTED_AUDIO}`}
          error={problem || undefined}
        >
          {(field) => (
            <div className="row">
              <input
                {...field}
                autoComplete="off"
                spellCheck={false}
                value={folder}
                onChange={(event) => setFolder(event.target.value)}
                placeholder="C:\Users\you\Music"
              />
              <button className="primary" disabled={!folder.trim() || busy} aria-busy={busy}>
                {busy ? 'Reading…' : 'Start'}
              </button>
            </div>
          )}
        </Field>
        {advice && <p className="hint">{advice}</p>}
        {scanning && (
          <div className="setup-scan">
            <p role="status">Finding music in your folder{scan.folder ? `, ${scan.folder}` : ''}. You can keep using your PC.</p>
            {/* ADR-0477: once the folder has been listed the server says how many files it holds and
                how many have been looked at; until then nothing is drawn, since a moving bar would
                be a guess */}
            {feel && filesKnown && (
              <p className="setup-scan-count">
                <StageRing label="Finding music" value={scan.done ?? 0} max={scan.found ?? 0} valueText={`${scan.done ?? 0} of ${scan.found} files looked at`} />
                <span aria-hidden="true"><RollingCount value={scan.done ?? 0} format={plainCount} /> of {scan.found} files looked at</span>
              </p>
            )}
            {cannotStop
              ? <p className="hint">This version of SelectaDJ can’t stop partway. It’s safe to leave it running.</p>
              : <Action working="Stopping…" run={stop}>Stop reading this folder</Action>}
          </div>
        )}
        {scan.status === 'done' && scan.music === 0 && <p role="status">No new music was found in that folder. Check the address or choose another folder with audio files.</p>}
        {scan.status === 'cancelled' && <p role="status">Stopped reading that folder. Nothing was moved or changed, and you can start again whenever you like.</p>}
        {scan.status === 'failed' && <p className="warn" role="alert">{scan.error}</p>}
      </form>
    </main>
  );
}
