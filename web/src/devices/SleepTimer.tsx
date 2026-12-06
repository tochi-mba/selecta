import { useEffect, useRef, type ReactNode } from 'react';
import type { SessionState } from './playbackWire';

// devices.sleep_timer (ADR-0475 G2 64, T-20261125-f25b): any device sets a deadline on the
// session with `set_sleep`; the server stores it and every device sees it. The speaker pauses
// once the server clock passes it, and its pause fades the music out as every pause does. Pause
// and Stop clear the deadline, so a timer never outlives the music it was set for.

export const SLEEP_CHOICES = [15, 30, 45, 60, 90, 120] as const;

type Send = (name: string, args?: Record<string, unknown>) => Promise<boolean>;

/** Minutes left on the timer, rounded up, or null with none set. */
export function sleepMinutesLeft(sleepAt: number | null | undefined, serverNow: number): number | null {
  if (typeof sleepAt !== 'number') return null;
  return Math.max(0, Math.ceil((sleepAt - serverNow) / 60));
}

/** The line under the choice: when the music stops, as a clock time on this device. */
export function sleepWords(sleepAt: number | null | undefined, serverNow: number, clockNow = Date.now() / 1000): string | null {
  const left = sleepMinutesLeft(sleepAt, serverNow);
  if (left === null || typeof sleepAt !== 'number') return null;
  const at = new Date((sleepAt - serverNow + clockNow) * 1000);
  const time = at.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  return left <= 1 ? `The music fades out within a minute, at ${time}.` : `The music fades out in ${left} minutes, at ${time}.`;
}

/** On the speaker: pause once the deadline passes. Every other device only shows it. */
export function useSleepTimer({ enabled, session, speakingHere, serverNow, send }: {
  enabled: boolean;
  session: SessionState | null | undefined;
  speakingHere: boolean;
  /** the server's clock, in seconds */
  serverNow: () => number;
  send: Send;
}): void {
  const latest = useRef({ serverNow, send });
  latest.current = { serverNow, send };
  const sleepAt = session?.sleep_at ?? null;
  const playing = session?.state === 'playing';
  useEffect(() => {
    if (!enabled || !speakingHere || !playing || sleepAt === null) return undefined;
    // waits of at most a minute, checked again after, so a laptop that slept catches up
    const left = () => (sleepAt - latest.current.serverNow()) * 1000;
    let timer = 0;
    const check = () => {
      if (left() <= 0) { void latest.current.send('pause'); return; }
      timer = window.setTimeout(check, Math.min(60_000, Math.max(250, left())));
    };
    check();
    return () => window.clearTimeout(timer);
  }, [enabled, speakingHere, playing, sleepAt]);
}

/** The choice in Play on: Off, or a number of minutes from now. Shown while music is playing. */
export function SleepTimerChoice({ sleepAt, serverNow, send }: { sleepAt: number | null | undefined; serverNow: number; send: Send }): ReactNode {
  const left = sleepMinutesLeft(sleepAt, serverNow);
  const words = sleepWords(sleepAt, serverNow);
  return (
    <div className="play-on-sleep" data-testid="sleep-timer">
      <label>
        Sleep timer{' '}
        <select value={left === null ? 'off' : 'on'} onChange={(event) => {
          const value = event.target.value;
          if (value === 'on') return;
          void send('set_sleep', { minutes: value === 'off' ? null : Number(value) });
        }}>
          <option value="off">Off</option>
          {left !== null && <option value="on">{left} min left</option>}
          {SLEEP_CHOICES.map((minutes) => <option key={minutes} value={String(minutes)}>{minutes} minutes</option>)}
        </select>
      </label>
      {words && <p className="play-on-hint" role="status">{words}</p>}
    </div>
  );
}
