import { useEffect, useRef } from 'react';
import { MOVE_TO_DEVICE_EVENT, type MoveToDevice } from '../devices/controller';

type Device = { device_id: string; name: string; online?: boolean };

/** lucy.actions `playback.moveTo`: the person accepted Lucy's "move the music to {device}", and the
 * card asks the shell to do it (`MOVE_TO_DEVICE_EVENT`). The programme that is playing moves there
 * from where it is, by the same ask as the speaker picker's Move (ADR-0475 G2): no new mix is made.
 * Off (the flag, or remote control), nothing answers and the card says the music can't be moved. */
export function useLucyMoves({ enabled, devices, ask }: {
  enabled: boolean;
  /** The person's devices as the holdings list has them. */
  devices: () => readonly Device[];
  /** Asks a device to take the music over (`usePlayOn().ask` with `move`). */
  ask: (device: { device_id: string; name: string }, mixId: null, move: true) => Promise<void>;
}) {
  const latest = useRef({ devices, ask });
  latest.current = { devices, ask };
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
      latest.current.ask({ device_id: device.device_id, name: device.name }, null, true).then(
        () => asked.reply({ ok: true, message: `Asked ${device.name} to carry on the music from here.` }),
        () => asked.reply({ ok: false, message: `Couldn’t ask ${device.name}. Try again.` }),
      );
    };
    window.addEventListener(MOVE_TO_DEVICE_EVENT, moving);
    return () => window.removeEventListener(MOVE_TO_DEVICE_EVENT, moving);
  }, [enabled]);
}
