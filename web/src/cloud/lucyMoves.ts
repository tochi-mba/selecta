import { useEffect, useRef } from 'react';
import { MOVE_TO_DEVICE_EVENT, type MoveToDevice } from '../devices/controller';
import { askWords, type AskState } from '../devices/playOn';

type Device = { device_id: string; name: string; online?: boolean };
type Waiting = { deviceId: string; name: string; asked: boolean; reply: MoveToDevice['reply'] };

/** lucy.actions `playback.moveTo`: the person accepted Lucy's "move the music to {device}", and the
 * card asks the shell to do it (`MOVE_TO_DEVICE_EVENT`). The programme that is playing moves there
 * from where it is, by the same ask as the speaker picker's Move (ADR-0475 G2): no new mix is made.
 * The card waits for the device's own answer (`usePlayOn().state`, bounded by the card's
 * `MOVE_WAIT_MS`) and reports it in the speaker picker's words (`askWords`): starting, or taken
 * over, is done; declined, a tap needed there, no music folder, or no answer is not.
 * Off (the flag, or remote control), nothing answers and the card says the music can't be moved. */
export function useLucyMoves({ enabled, devices, ask, state }: {
  enabled: boolean;
  /** The person's devices as the holdings list has them. */
  devices: () => readonly Device[];
  /** Asks a device to take the music over (`usePlayOn().ask` with `move`). */
  ask: (device: { device_id: string; name: string }, mixId: null, move: true) => Promise<void>;
  /** What the asked device has said so far (`usePlayOn().state`); null once nothing is pending. */
  state: AskState;
}) {
  const latest = useRef({ devices, ask });
  latest.current = { devices, ask };
  const waiting = useRef<Waiting | null>(null);

  // the device's answer, as the speaker picker hears it
  useEffect(() => {
    const one = waiting.current;
    if (!one) return;
    if (!state) {
      // the ask was settled and forgotten: the device has become the speaker
      if (one.asked) {
        waiting.current = null;
        one.reply({ ok: true, message: `The music is on ${one.name} now.` });
      }
      return;
    }
    if (state.deviceId !== one.deviceId) return;
    if (state.phase === 'asking') {
      one.asked = true;
      return;
    }
    waiting.current = null;
    if (state.phase === 'starting') one.reply({ ok: true, message: `${one.name} is taking the music over from here.` });
    else one.reply({ ok: false, message: askWords(state.phase, one.name) });
  }, [state]);

  useEffect(() => {
    if (!enabled) return undefined;
    const moving = (event: Event) => {
      const asked = (event as CustomEvent<MoveToDevice>).detail;
      if (!asked) return;
      event.preventDefault();
      const named = asked.name?.toLocaleLowerCase();
      const device = latest.current.devices().find((one) => (asked.deviceId && one.device_id === asked.deviceId) || (!!named && one.name.toLocaleLowerCase() === named));
      if (!device) {
        asked.reply({ ok: false, message: `${asked.name ?? 'That device'} isn’t one of your devices that’s open. Open SelectaDJ on it, then ask Lucy again.` });
        return;
      }
      if (device.online === false) {
        asked.reply({ ok: false, message: `${device.name} isn’t open right now. Open SelectaDJ on it, then ask Lucy again.` });
        return;
      }
      waiting.current = { deviceId: device.device_id, name: device.name, asked: false, reply: asked.reply };
      latest.current.ask({ device_id: device.device_id, name: device.name }, null, true).catch(() => {
        waiting.current = null;
        asked.reply({ ok: false, message: `Couldn’t ask ${device.name}. Try again.` });
      });
    };
    window.addEventListener(MOVE_TO_DEVICE_EVENT, moving);
    return () => window.removeEventListener(MOVE_TO_DEVICE_EVENT, moving);
  }, [enabled]);
}
