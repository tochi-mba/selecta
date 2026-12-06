import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { showToast } from '../ui/toasts';
import { capabilities, currentFacts, deviceKind, speakerWarning, type DeviceKind } from './deviceInfo';
import { askWords, TAP_WAIT_MS, type AskState } from './playOn';
import { PlayOnSheet } from './PlayOnSheet';
import { SpeakerChip } from './SpeakerChip';
import { chipWords, hereLabel, movedWords, musicUnderWay, playOnRows, pressFor, soundOn, speakerNow, startedWords, type PlayOnRow, type SpeakerFacts, type SpeakerNow } from './speakerSwitch';
import type { Situation } from './whereToPlay';

// devices.speaker_picker: the state behind the one "where the music plays" control and its Play on
// list. A press on a row asks for the move (the shell's own ways of doing it, `act`), keeps the list
// open while the other device answers, and only when the session really names the new device does
// it close the list and say so, with Move back. A move the other device refused, or never answered,
// is said on its row, or in a notice when the list was closed meanwhile.

type Device = { device_id: string; name: string };
export type SpeakerActions = {
  /** this browser is the speaker and another of its tabs plays: carry on in this tab */
  thisTab: () => void;
  /** the music under way moves to this device, from where it is */
  moveHere: () => void;
  /** nothing is under way: this device starts its mix */
  startHere: () => void;
  /** the music under way moves to that device, from where it is */
  moveTo: (device: Device) => void;
  /** nothing is under way: that device is asked to start the mix */
  startOn: (device: Device) => void;
};

/** How long a move may stand as "Moving to" with no answer before the control lets it go. */
export const MOVE_WAIT_MS = 25_000;
/** What an asked device can say that means the music did not move. */
const DID_NOT_MOVE = new Set(['no_answer', 'offline', 'failed', 'declined', 'no_mix', 'needs_music']);

type Moving = { to: string; toName: string; from: { id: string; name: string; here: boolean } | null; kind: 'move' | 'start' | 'tab'; at: number };

const lowerFirst = (words: string) => words.charAt(0).toLowerCase() + words.slice(1);
const thisKind = (): DeviceKind => (typeof navigator === 'undefined' ? 'laptop' : deviceKind(currentFacts()));

/** T-20261130-8953: Play opened the list because the rule asks the person to choose (ADR-0475
 * rule 4). It then offers Make this my default, and may carry a note (the default isn't open). */
type Choosing = { note: string | null };

export function useSpeakerSwitch({ enabled, facts, thisDeviceId, situation, playableHere, hereSongs = 0, musicHere, mixAnywhere, asking, serverNow, devicesPath, refresh, act, onChose, extra = null }: {
  enabled: boolean;
  facts: SpeakerFacts;
  thisDeviceId: string | null;
  situation: Situation | null;
  playableHere: boolean;
  hereSongs?: number;
  musicHere: boolean;
  mixAnywhere?: boolean;
  asking: AskState;
  /** the server's clock, in seconds */
  serverNow: () => number;
  devicesPath: string | null;
  /** read the devices again (the list was just opened) */
  refresh?: () => void;
  act: SpeakerActions;
  /** a device was pressed in the list Play opened to choose (`choose`), with or without Make this
   * my default (useWhereToPlay saves it and may offer to make it usual) */
  onChose?: (device: Device, makeDefault: boolean) => void;
  /** more choices for the music under way, shown in Play on when it was not opened by Play */
  extra?: ReactNode;
}): { on: boolean; now: SpeakerNow; chip: (variant: 'mini' | 'page') => ReactNode; sheet: ReactNode; choose: (note?: string | null) => void } {
  const kind = useMemo(thisKind, []);
  // an iPhone makes sound only with its screen on: said before it is chosen, not after
  const warning = useMemo(() => (typeof navigator === 'undefined' ? null : speakerWarning(kind, capabilities(currentFacts()))), [kind]);
  const here = hereLabel(kind);
  const now = speakerNow(facts);
  const [open, setOpen] = useState(false);
  const [choosing, setChoosing] = useState<Choosing | null>(null);
  const [makeDefault, setMakeDefault] = useState(false);
  const [moving, setMoving] = useState<Moving | null>(null);
  const list = playOnRows({ now, situation, thisDeviceId, here, playableHere, hereSongs, musicHere, mixAnywhere, serverNow: serverNow() });
  const latest = useRef({ now, act, open, choosing, makeDefault, onChose });
  latest.current = { now, act, open, choosing, makeDefault, onChose };

  const nameOf = (id: string | null): string | null => {
    if (!id) return null;
    if (id === thisDeviceId) return lowerFirst(here);
    if ((now.kind === 'elsewhere' || now.kind === 'offline') && now.deviceId === id) return now.name;
    return situation?.devices.find((device) => device.device_id === id)?.name ?? null;
  };

  const press = (row: Pick<PlayOnRow, 'deviceId' | 'name' | 'here' | 'action'>) => {
    const at = latest.current.now;
    const what = pressFor({ ...row, subname: null, current: false, online: true, detail: '' }, at);
    if (!what) return;
    // only a device that is playing now can be moved back to (not one that stopped answering)
    const fromId = soundOn(at, thisDeviceId);
    const fromName = nameOf(fromId);
    setMoving({
      to: row.deviceId, toName: row.here ? lowerFirst(here) : row.name,
      from: fromId && fromName && fromId !== row.deviceId ? { id: fromId, name: fromName, here: fromId === thisDeviceId } : null,
      kind: what.kind === 'this_tab' ? 'tab' : what.kind === 'start_here' || what.kind === 'start_on' ? 'start' : 'move',
      at: Date.now(),
    });
    // chosen from the list Play opened: said back to the rule's own hook (the default, the offer)
    if (latest.current.choosing && row.deviceId) latest.current.onChose?.({ device_id: row.deviceId, name: row.here ? lowerFirst(here) : row.name }, latest.current.makeDefault);
    const doing = latest.current.act;
    if (what.kind === 'this_tab') doing.thisTab();
    else if (what.kind === 'move_here') doing.moveHere();
    else if (what.kind === 'start_here') doing.startHere();
    else if (what.kind === 'move_to') doing.moveTo({ device_id: what.deviceId, name: what.name });
    else doing.startOn({ device_id: what.deviceId, name: what.name });
  };
  const pressRef = useRef(press);
  pressRef.current = press;

  // it landed: the session names the device it was sent to
  const playingOn = soundOn(now, thisDeviceId);
  useEffect(() => {
    if (!moving || playingOn !== moving.to) return;
    setMoving(null);
    setOpen(false);
    setChoosing(null);
    const back = moving.from;
    const said = moving.kind === 'tab' ? 'Now playing in this tab.' : moving.kind === 'start' ? startedWords(moving.toName) : movedWords(moving.toName);
    showToast(said, {
      success: true,
      actions: back && moving.kind === 'move' ? [{
        label: back.here ? 'Move back here' : `Move back to ${back.name}`,
        run: () => pressRef.current({ deviceId: back.id, name: back.name, here: back.here, action: 'Move back' }),
      }] : undefined,
    });
  }, [moving, playingOn]);

  // it did not move: said on its row while the list is open, or once in a notice if it was closed
  const phase = asking?.phase;
  const askedId = asking?.deviceId;
  useEffect(() => {
    if (!moving || !phase || askedId !== moving.to || !DID_NOT_MOVE.has(phase)) return;
    setMoving(null);
    if (!latest.current.open) showToast(askWords(phase, moving.toName), { tone: 'problem' });
  }, [moving, phase, askedId]);

  // nothing more was heard: stop saying "Moving to" (a tap on the other device has longer)
  useEffect(() => {
    if (!moving) return undefined;
    const wait = phase === 'needs_gesture' ? TAP_WAIT_MS : MOVE_WAIT_MS;
    const timer = window.setTimeout(() => setMoving((still) => (still === moving ? null : still)), Math.max(0, moving.at + wait - Date.now()));
    return () => window.clearTimeout(timer);
  }, [moving, phase]);

  const goingTo = moving && moving.kind !== 'tab' && moving.to !== thisDeviceId ? moving.toName : null;
  const words = enabled ? chipWords(now, here, goingTo) : null;
  const underWay = musicUnderWay(now);
  const openList = () => { setChoosing(null); setOpen(true); refresh?.(); };
  // T-20261130-8953: Play asks the person to choose, in this same list
  const choose = (note: string | null = null) => { setChoosing({ note }); setMakeDefault(false); setOpen(true); refresh?.(); };
  const close = () => { setOpen(false); setChoosing(null); };
  const chip = (variant: 'mini' | 'page') => (words ? <SpeakerChip words={words} variant={variant} open={open} underWay={underWay} onOpen={openList} /> : null);
  const sheet = enabled && open ? (
    <PlayOnSheet list={list} words={chipWords(now, here)} underWay={underWay} asking={asking} startingHere={facts.starting}
      hereKind={kind} hereWarning={warning} devicesPath={devicesPath} onPress={press} onClose={close}
      choosing={choosing ? { note: choosing.note, makeDefault, setMakeDefault } : null} extra={choosing ? null : extra} />
  ) : null;
  return { on: enabled, now, chip, sheet, choose };
}
