import type { MutableRefObject } from 'react';
import type { MixData } from '../api';
import type { FlagId } from '../flags';
import type { HoldingsView } from '../devices/useHoldings';
import type { usePlayOn } from '../devices/playOn';
import type { Remote } from '../devices/useRemote';
import { createElement } from 'react';
import { SleepTimerChoice, useSleepTimer } from '../devices/SleepTimer';
import { useSpeakerSwitch } from '../devices/useSpeakerSwitch';
import { cloudHeld, type CloudHeld, type Situation } from '../devices/whereToPlay';
import type { LocalFirstPlayer, useLocalFirstPlayer } from './deviceMusicPlayer';

// devices.speaker_picker in the Cloud shell: what CloudShell knows (the playback session, the
// devices and what each holds, the cloud library, the mix here or the programme playing elsewhere)
// handed to the one "where the music plays" control, and the shell's own ways of moving the music.
// Kept out of CloudShell.tsx so the shell stays under the file-length cap.

type Playback = ReturnType<typeof useLocalFirstPlayer>['device'];

export function useShellSpeaker({ on, playback, player, shellPlayer, hereOnPurpose, holdings, cloudSongs, remote, remoteMix, data, setMixData, songOrder, newest, playOn, currentMixId, followsHere, hereSongs, devicesPath, onChose }: {
  on: (id: FlagId) => boolean;
  playback: Playback;
  /** the player itself, to say the next start moves the music here from whoever has it */
  player: LocalFirstPlayer;
  /** the player as the pages use it (its Play asks where to play first) */
  shellPlayer: LocalFirstPlayer;
  /** set before a press that means "play here", so Play does not ask where to play */
  hereOnPurpose: MutableRefObject<boolean>;
  holdings: HoldingsView;
  cloudSongs: CloudHeld | null;
  remote: Remote | null;
  /** the programme playing on another device, as this device's mix would hold it */
  remoteMix: MixData['mix'];
  data: MixData;
  setMixData: (next: MixData) => void;
  songOrder: readonly number[];
  newest: { mix_id: string; ids?: number[] } | null;
  playOn: ReturnType<typeof usePlayOn>;
  currentMixId: () => string | null;
  /** this device has music of its own ready to play */
  followsHere: boolean;
  /** songs of the programme playing elsewhere that this device holds itself */
  hereSongs: number;
  devicesPath: string | null;
  /** a device was chosen in Play on opened by Play (useWhereToPlay's `chose`) */
  onChose?: (device: { device_id: string; name: string }, makeDefault: boolean) => void;
}) {
  const thisDeviceId = playback.device?.id ?? null;
  // what a press would play: the programme under way elsewhere, else this device's mix, else the
  // account's newest saved mix (which another device can be asked to start)
  const mixIds = remote ? remoteMix.map((item) => item.song_id) : data.mix.length ? [...songOrder] : newest?.ids ?? [];
  const situation: Situation | null = holdings.devices ? {
    devices: holdings.devices, defaultId: holdings.defaultId, thisDeviceId, mixIds, ids: holdings.ids, speaker: null,
    ...(cloudSongs ? { cloud: cloudSongs } : {}),
  } : null;
  const inCloud = situation ? cloudHeld(situation) > 0 : false;
  // devices.sleep_timer (ADR-0475 G2 64): the speaker pauses at the deadline; Play on offers the choice
  const sleepOn = on('devices.sleep_timer') && on('devices.remote_control');
  const session = playback.view?.session;
  useSleepTimer({ enabled: sleepOn, session, speakingHere: playback.isSpeaker(), serverNow: playback.serverNow, send: playback.send });
  const sleep = sleepOn && session?.state === 'playing' && session.active_device_id
    ? createElement(SleepTimerChoice, { sleepAt: session.sleep_at, serverNow: playback.serverNow(), send: playback.send })
    : null;
  return useSpeakerSwitch({
    enabled: on('devices.speaker_picker') && on('devices.remote_control'),
    facts: { view: playback.view, speakingHere: playback.isSpeaker(), starting: playback.starting, otherTab: playback.otherTab, carryOn: playback.carryOn, carryOnStopped: playback.carryOnStopped },
    thisDeviceId, situation,
    playableHere: remote ? hereSongs > 0 || inCloud : followsHere || inCloud,
    hereSongs: remote ? hereSongs : 0,
    musicHere: remote ? remoteMix.length > 0 : data.mix.length > 0,
    mixAnywhere: remoteMix.length > 0 || data.mix.length > 0 || !!newest,
    asking: playOn.state, serverNow: playback.serverNow, devicesPath, refresh: holdings.refresh, onChose, extra: sleep,
    act: {
      // the other tab stops first, then this one carries on from where the music is (audioTab.ts)
      thisTab: () => { void shellPlayer.togglePause(); },
      moveHere: () => {
        playOn.reset();
        if (!remote) { void player.playHereInstead(); return; }
        // this device's mix becomes the programme, and it takes over from the song and the place
        // the music is at, without asking again (the person chose it)
        const at = remote.session.song_index;
        const offset = remote.positionMs() / 1000;
        setMixData({ ...data, mix: remoteMix });
        player.startMovingOnce = true;
        hereOnPurpose.current = true;
        void shellPlayer.playFrom(at, offset);
      },
      startHere: () => { hereOnPurpose.current = true; void shellPlayer.playFrom(0); },
      // ADR-0475 G2 (58): the asked device takes the programme over from where it is
      moveTo: (device) => { void playOn.ask(device, null, true); },
      startOn: (device) => { void playOn.ask(device, currentMixId() ?? newest?.mix_id ?? null); },
    },
  });
}
