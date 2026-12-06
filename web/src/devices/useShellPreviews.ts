import { useEffect, useRef } from 'react';
import { connectMainPlayer, mainPlayerTouched, stopPreviewsOnly } from '../audio/focus';
import { sayThisTabIsPlaying, whenAnotherTabPlays } from '../state/tabs';
import { showToast } from '../ui/toasts';

// ADR-0475 F44 (T-20261124-2629): one sound per device, previews included. A preview (a harmonic
// match, a transition) in one tab while another tab of this browser plays the mix used to sound
// over it in the Cloud shell, which never joined the audio focus (audio/focus.ts) the local app
// uses. Here the shell's player is the mix for that focus, so:
// - a preview in this tab pauses the mix here and brings it back when it ends (focus.ts's rule);
// - a preview in another tab pauses the mix here, with one line saying why;
// - the mix starting here stops a preview playing in another tab.
// Which tab of the device plays the mix itself stays audioTab.ts's job: a mix start in another
// tab never pauses this one through here (that would tell the session paused under the new tab).

type ShellPlayer = { state: { phase: string }; togglePause: () => Promise<void> };

export const PREVIEW_ELSEWHERE_WORDS = 'A preview is playing in another tab, so the mix paused here. Press Play to carry on.';

export function useShellPreviews({ player, speaking, playing }: {
  player: ShellPlayer;
  /** this tab makes the device's sound (usePlaybackDevice's isSpeaker) */
  speaking: () => boolean;
  /** the mix is playing in this tab now */
  playing: boolean;
}): void {
  const latest = useRef({ player, speaking });
  latest.current = { player, speaking };

  useEffect(() => {
    const isPlaying = () => latest.current.speaking() && latest.current.player.state.phase === 'playing';
    connectMainPlayer({
      isPlaying,
      pause: () => (isPlaying() ? latest.current.player.togglePause() : undefined),
      resume: () => (latest.current.speaking() && latest.current.player.state.phase === 'paused' ? latest.current.player.togglePause() : undefined),
    });
    return () => connectMainPlayer(null);
  }, []);

  // the mix starts here: a preview in another tab stops (it never pauses another tab's mix)
  useEffect(() => { if (playing) sayThisTabIsPlaying('mix'); }, [playing]);

  useEffect(() => whenAnotherTabPlays((kind) => {
    // a preview here stops whatever started there; only a preview there pauses the mix here
    stopPreviewsOnly();
    if (kind !== 'preview') return;
    if (!(latest.current.speaking() && latest.current.player.state.phase === 'playing')) return;
    mainPlayerTouched();
    void latest.current.player.togglePause();
    showToast(PREVIEW_ELSEWHERE_WORDS);
  }), []);
}
