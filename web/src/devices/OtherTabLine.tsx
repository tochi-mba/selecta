// ADR-0475 F: this browser is the speaker, and another of its tabs makes the sound. One quiet
// line, and the press that moves the sound here (the other tab stops first).
export function OtherTabLine({ onPlayHere, gone = false, stopped = false }: { onPlayHere: () => void; gone?: boolean; stopped?: boolean }) {
  // `gone`: that tab closed, or (`stopped`, T-20261125-13c6) only stopped playing; this one
  // carries on from where the music was, with a press here
  return (
    <p className="asked-to-play" role="status" data-testid="other-tab" data-gone={gone || undefined}>
      <span className="asked-to-play-words">{gone ? (stopped ? 'The other tab stopped playing.' : 'The tab that was playing closed.') : 'Playing in another tab.'}</span>
      <button type="button" className={gone ? 'primary' : undefined} onClick={onPlayHere}>{gone ? 'Carry on here' : 'Play in this tab instead'}</button>
    </p>
  );
}
