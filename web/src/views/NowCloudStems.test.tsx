import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MixItem } from '../api';
import { SetPlayer } from '../player';
import { status } from '../test/backend';
import { CloudPreparedTransitions, playedKey, StemSurfacesContext, type StemSurfaces } from './liveTransitions';
import { CLOUD_MAKING_WORDS, Now } from './Now';

// A browser mix's next transition, worked out as it plays (`status: 'none'`), so the Now panel
// draws its live transition: from the cloud library when that is making it, else this device.
const first: MixItem = { position: 0, song_id: 1, artist: 'Burna Boy', title: 'First', duration: 20, bpm: 120, key: '8A', locked: false, seam: null };
const next: MixItem = { ...first, position: 1, song_id: 2, title: 'Second', seam: { settings: { move: 'vocal_ride' }, state: { status: 'none', key: '' } } };
const set = [first, next];

const DEVICE_LINE = 'No stems for this transition: the stem splitter isn’t downloaded on this device.';
const surfaces: StemSurfaces = {
  stemMoves: [],
  readiness: (key) => (key === playedKey(1, 2) ? <p className="warn">{DEVICE_LINE}</p> : null),
  offer: () => null,
  listenNotice: null,
};

function nowPanel(prepared: Record<string, 'ready' | 'working'>) {
  const player = new SetPlayer(() => set, () => {});
  return (
    <CloudPreparedTransitions.Provider value={prepared}>
      <StemSurfacesContext.Provider value={surfaces}>
        <Now status={status()} mix={set} mixName="Test mix" canUndo={false}
          refreshMix={() => {}} setMixData={() => {}} refreshStatus={() => {}}
          analysisAvailable={false} waveformOf={async () => [0.2, 0.5, 0.3]}
          player={player} now={{ ...player.state, phase: 'playing', position: 0, songTime: 2, duration: 20, seamAt: 12, nextReady: false }}
          setView={() => {}} notify={() => {}} stage={false} toggleStage={() => {}} />
      </StemSurfacesContext.Provider>
    </CloudPreparedTransitions.Provider>
  );
}

describe('the Now panel on a transition the cloud library makes', () => {
  it('says the cloud library is making it, and not what this device lacks for stems', async () => {
    render(nowPanel({ [playedKey(1, 2)]: 'working' }));
    expect(await screen.findByText('Being made in your cloud library')).toBeInTheDocument();
    expect(screen.getByText(CLOUD_MAKING_WORDS)).toBeInTheDocument();
    expect(screen.queryByText(DEVICE_LINE)).toBeNull();
  });

  it('keeps the device stems line for a transition this device makes', async () => {
    render(nowPanel({}));
    expect(await screen.findByText(DEVICE_LINE)).toBeInTheDocument();
    expect(screen.queryByText('Being made in your cloud library')).toBeNull();
  });
});
