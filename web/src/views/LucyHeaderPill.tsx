import { useState } from 'react';
import { useFlags } from '../flags';
import { useLucyHost } from '../lucy/LucyHost';
import { LucyFace } from '../lucy/face/LucyFace';
import { Icon } from '../ui/Icon';
import '../styles/lucy.css';
import '../styles/lucy-surfaces.css';

/** Ubiquitous Lucy entry button inside the top ContextBar on every page.
 * Asleep static SVG at rest (0 frames); wakes on hover/focus or while a background run is live,
 * expanding into the compact Background Runner chip when a mix is building or ready for review. */
export function LucyHeaderPill() {
  const on = useFlags();
  const host = useLucyHost();
  const [hovered, setHovered] = useState(false);

  if (!host.available) return null;

  const isRunningChip = Boolean(host.runnerNote);
  const label = host.runnerNote
    ? `Lucy: ${host.runnerNote}`
    : host.mode === 'drawer'
      ? 'Close Lucy'
      : 'Ask Lucy (L)';

  return (
    <button
      type="button"
      className={`context-button lucy-header-pill${isRunningChip ? ' is-active-chip' : ''}${host.mode !== 'closed' ? ' is-open' : ''}`}
      data-focus-key="lucy-header-pill"
      aria-label={label}
      aria-expanded={host.mode !== 'closed'}
      title={label}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={() => setHovered(true)}
      onBlur={() => setHovered(false)}
      onClick={() => (host.mode === 'drawer' ? host.close() : host.openDrawer())}
    >
      {on('lucy.character') ? (
        <LucyFace
          size="pill"
          mood={host.mood === 'asleep' && hovered ? 'idle' : host.mood}
          awake={hovered || host.mood !== 'asleep'}
          beatHalo={host.mode !== 'closed' || isRunningChip}
        />
      ) : (
        <Icon name="thread" size="toolbar" />
      )}
      <span className={isRunningChip ? 'lucy-pill-note' : 'context-label'}>
        {host.runnerNote ?? 'Lucy'}
      </span>
    </button>
  );
}
