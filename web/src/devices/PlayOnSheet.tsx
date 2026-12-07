import type { ReactNode } from 'react';
import { Drawer } from '../ui/controls';
import { Icon, type IconName } from '../ui/Icon';
import { PageLink } from '../shell/PageLink';
import type { DeviceKind } from './deviceInfo';
import { askWords, stillAsking, type AskState } from './playOn';
import type { ChipWords, PlayOnList, PlayOnRow } from './speakerSwitch';
import './speakerSwitch.css';

// devices.speaker_picker, "Play on": every device of the person's, in one list. This device first
// (by the words for the one in their hand), then the one playing, then the ones that can play this
// mix with how much of it, then the ones that can't with the reason, and the ones not open folded
// away. One press on a row moves the music there from the same place, or starts it there. The list
// stays open while the other device answers, and says what it was told on that row.

/** Each device's own mark (T-20261130-d2d9): a phone, a tablet, a computer, or a speaker when the
 * holdings do not say (or it is a TV, which plays to a room like one). */
export function markFor(kind: DeviceKind | undefined): IconName {
  if (kind === 'phone' || kind === 'tablet') return kind;
  if (kind === 'laptop' || kind === 'desktop') return 'system';
  return 'speaker';
}

export function PlayOnSheet({ list, words, underWay, asking, startingHere, hereKind, hereWarning, devicesPath, onPress, onClose, choosing = null, extra = null }: {
  list: PlayOnList;
  words: ChipWords | null;
  underWay: boolean;
  /** what the device asked to play has said (usePlayOn) */
  asking: AskState;
  /** this tab was pressed to take the sound and is starting */
  startingHere: boolean;
  hereKind: DeviceKind;
  /** said under this device's row before it is chosen (an iPhone must keep its screen on) */
  hereWarning: string | null;
  /** the Devices page, to rename a device or choose the default speaker; null when not here */
  devicesPath: string | null;
  onPress: (row: PlayOnRow) => void;
  onClose: () => void;
  /** T-20261130-8953: opened by Play to choose where the music plays (ADR-0475 rule 4), in place of
   * the older Where should the music play? dialog: a note, and Make this my default */
  choosing?: { note: string | null; makeDefault: boolean; setMakeDefault: (on: boolean) => void } | null;
  /** more choices for the music under way, under the list (devices.sleep_timer's sleep timer) */
  extra?: ReactNode;
}) {
  const busy = stillAsking(asking) || startingHere;
  const said = (row: PlayOnRow) => (asking && asking.deviceId === row.deviceId ? askWords(asking.phase, row.name) : null);
  return (
    <Drawer title="Play on" onClose={onClose}>
      <div className="play-on" data-testid="play-on-sheet">
        {words && <p className="play-on-now">{words.sentence}.</p>}
        {underWay && <p className="play-on-hint">Choose a device and the music carries on there from the same place in the song.</p>}
        {choosing && <p className="play-on-hint" role="status" data-testid="play-on-choose">{choosing.note ?? 'Choose where the music plays.'}</p>}
        <ul className="play-on-list" aria-label="Your devices">
          {list.rows.map((row) => {
            const told = said(row);
            return (
              <li key={row.deviceId} className="play-on-row" data-current={row.current || undefined} data-usable={row.action ? true : undefined} data-attention={row.attention || undefined} data-here={row.here || undefined}>
                <span className="play-on-mark" aria-hidden="true" data-kind={row.here ? hereKind : row.kind ?? undefined}>
                  <Icon name={markFor(row.here ? hereKind : row.kind)} />
                </span>
                <span className="play-on-words">
                  <b dir="auto">{row.name}</b>
                  {row.subname && <span className="play-on-sub" dir="auto">{row.subname}</span>}
                  <span className="play-on-detail">{row.detail}</span>
                  {told && <span className="play-on-told" role="status" data-testid="play-on-told">{told}</span>}
                  {row.here && row.action && hereWarning && !told && <span className="play-on-warning">{hereWarning}</span>}
                </span>
                {row.action ? (
                  <button type="button" className={row.attention ? 'primary' : undefined} disabled={busy} aria-busy={told && stillAsking(asking) ? true : undefined}
                    aria-label={`${row.action}: ${row.name}. ${row.detail}`} onClick={() => onPress(row)} data-testid="play-on-press">
                    {row.action}
                  </button>
                ) : row.current && row.online ? (
                  // the words beside it already say "Playing now" or "Paused": the tick only marks the row
                  <span className="play-on-current" data-testid="play-on-current"><Icon name="check" /></span>
                ) : null}
              </li>
            );
          })}
        </ul>
        {list.away.length > 0 && (
          <details className="play-on-away">
            <summary>Not open right now ({list.away.length})</summary>
            <ul>
              {list.away.map((row) => <li key={row.deviceId}><b dir="auto">{row.name}</b> <span>{row.detail}</span></li>)}
            </ul>
            <p>Open SelectaDJ on one of them to play there.</p>
          </details>
        )}
        {extra}
        {choosing && (
          <label className="play-on-default" data-testid="play-on-default">
            <input type="checkbox" checked={choosing.makeDefault} onChange={(event) => choosing.setMakeDefault(event.target.checked)} />
            Make this my default
          </label>
        )}
        {devicesPath && <p className="play-on-foot"><PageLink to={devicesPath} onClick={onClose}>Rename devices or choose a default speaker</PageLink></p>}
      </div>
    </Drawer>
  );
}
