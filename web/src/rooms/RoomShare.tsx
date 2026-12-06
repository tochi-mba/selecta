import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { Workspace } from '../ui/controls';
import { CopyButton } from '../ui/CopyButton';
import { Icon } from '../ui/Icon';
import { growFrom, useFeelPart } from './feelHooks';
import { qrSvg } from './qr';

// How guests get in: the QR code, the room code in large type, and the link with Copy. The same
// three are shown again at full size (RoomQrScreen) for a wall, a TV or a phone held up across
// the room.

/** Copy the room's link: each button says "Copied" for a moment where it was pressed, and a screen
 * reader hears it once (ui/CopyButton). */
export function CopyLink({ link, children, ...rest }: { link: string; children: string; className?: string; 'aria-label'?: string }) {
  return <CopyButton type="button" {...rest} text={link} said="Link copied." refused="Couldn’t copy the link. Select it and copy it yourself.">{children}</CopyButton>;
}

/** The room code. When it has just arrived (a room opened here, with moments on) its characters
 * come in one after another; a screen reader hears the code once, whole, either way. */
function RoomCode({ code, arriving, testId }: { code: string | null; arriving: boolean; testId?: string }) {
  if (!arriving || !code) return <p className="room-code" data-testid={testId}>{code}</p>;
  return (
    <p className="room-code" data-testid={testId}>
      <span className="visually-hidden">{code}</span>
      <span className="room-code-chars" data-stagger="" aria-hidden="true">
        {[...code].map((char, index) => <span key={index} style={{ '--i': index } as CSSProperties}>{char}</span>)}
      </span>
    </p>
  );
}

export function RoomShare({ name, code, link, onFullScreen, arriving = false }: {
  name: string; code: string | null; link: string;
  /** `from` is where the small code was, so the large one can grow out of it */
  onFullScreen: (from?: DOMRect) => void;
  /** the room was just opened on this page: the code and the QR arrive as a moment (ADR-0477) */
  arriving?: boolean;
}) {
  const moments = useFeelPart('moments');
  const wave = arriving && moments;
  return (
    <section className="room-card room-share" aria-labelledby="share-title">
      <header className="room-card-head">
        <h3 id="share-title">Invite guests</h3>
      </header>
      {link && (
        <div className="room-share-body">
          <button type="button" className="room-qr-button" onClick={(event) => onFullScreen(event.currentTarget.querySelector('.room-qr')?.getBoundingClientRect())} aria-label="Show QR code full screen" title="Show full screen">
            <span className="room-qr" data-testid="room-qr" data-link={link} data-qr-wave={wave || undefined} dangerouslySetInnerHTML={{ __html: qrSvg(link, `QR code to join ${name}`, wave) }} />
          </button>
          <div className="room-share-words">
            <p className="room-eyebrow">Room code</p>
            <RoomCode code={code} arriving={wave} testId="room-code" />
            <div className="room-link">
              <a href={link} target="_blank" rel="noreferrer" title={link}>{link.replace(/^https?:\/\//, '')}</a>
              <CopyLink link={link} className="room-copy" aria-label="Copy link">Copy</CopyLink>
            </div>
            <p className="room-help">Guests scan the code or open the link. No app, no account.</p>
          </div>
        </div>
      )}
    </section>
  );
}

/** The QR code and room code as large as the screen allows, for everyone in the room to scan. */
export function RoomQrScreen({ name, code, link, onClose, from }: {
  name: string; code: string | null; link: string; onClose: () => void;
  /** where the small code was on the page when this was opened from it; it grows from there */
  from?: DOMRect | null;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const large = useRef<HTMLDivElement>(null);
  const [full, setFull] = useState(false);
  // shown to a room full of guests on purpose: the code comes in as a moment each time it is opened
  const wave = useFeelPart('moments');
  // ADR-0477: opened from the card, the code enlarges out of the small one. Measured on the next
  // frame, once the view is laid out, and before that frame is painted.
  const grownFrom = useRef(from);
  useEffect(() => {
    const start = grownFrom.current;
    if (!start) return undefined;
    const frame = window.requestAnimationFrame(() => { if (large.current) growFrom(large.current, start); });
    return () => window.cancelAnimationFrame(frame);
  }, []);
  useEffect(() => {
    const changed = () => setFull(document.fullscreenElement === stage.current);
    document.addEventListener('fullscreenchange', changed);
    return () => {
      document.removeEventListener('fullscreenchange', changed);
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined); // a page that is not full screen any more needs nothing
    };
  }, []);
  const toggle = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await stage.current?.requestFullscreen();
    } catch { /* the browser said no: the large view stays as it is */ }
  };
  return (
    <Workspace title={`Join ${name}`} onClose={onClose}>
      <div className="room-qr-screen" ref={stage} data-testid="room-qr-screen">
        <div ref={large} className="room-qr room-qr-large" data-qr-wave={wave || undefined} dangerouslySetInnerHTML={{ __html: qrSvg(link, `QR code to join ${name}`, wave) }} />
        <div className="room-qr-words">
          <p className="room-eyebrow">Scan to ask for songs</p>
          <p className="room-qr-name">{name}</p>
          <RoomCode code={code} arriving={wave} />
          <p className="room-qr-link">{link.replace(/^https?:\/\//, '')}</p>
          {typeof document !== 'undefined' && document.fullscreenEnabled && (
            <button type="button" className="room-qr-full" onClick={() => void toggle()}><Icon name="expand" size="toolbar" /> {full ? 'Leave full screen' : 'Fill the screen'}</button>
          )}
        </div>
      </div>
    </Workspace>
  );
}
