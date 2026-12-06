import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AskState } from './playOn';
import type { SessionView } from './playbackWire';
import { useSpeakerSwitch, type SpeakerActions } from './useSpeakerSwitch';
import type { Situation } from './whereToPlay';

// devices.speaker_picker: the control, the list it opens, and a move from the press to the music
// really being somewhere else, said once with Move back. Nothing is said before the session says it.

const toasts = vi.hoisted(() => ({ show: vi.fn() }));
vi.mock('../ui/toasts', () => ({ showToast: toasts.show, Toaster: () => null }));

const NOW = 1_800_000_000;
const view = (speaker: SessionView['speaker'], id: string | null, name: string | null): SessionView => ({
  session: speaker === 'none' ? null : { mix_revision_id: null, song_index: 1, offset_ms: 0, anchor_at: NOW, state: 'playing', active_device_id: id, lease_expires_at: NOW + 60, seq: 2 },
  speaker, speaker_device_id: id, speaker_name: name, ask_before_playing_here: false, server_time: NOW,
});
const situation: Situation = {
  thisDeviceId: 'phone', defaultId: null, speaker: null, mixIds: [1, 2],
  devices: [
    { device_id: 'phone', name: 'Safari on iPhone', last_seen_at: NOW, online: true, songs: 0, reported_at: null },
    { device_id: 'laptop', name: 'Tochi’s laptop', last_seen_at: NOW, online: true, songs: 50, reported_at: NOW },
  ],
  ids: new Map([['laptop', new Set([1, 2])]]),
  cloud: { ids: new Set([1, 2]), songs: 2 },
};

function Harness({ seen, speakingHere = false, asking = null, act: doing, enabled = true }: { seen: SessionView; speakingHere?: boolean; asking?: AskState; act: SpeakerActions; enabled?: boolean }) {
  const speaker = useSpeakerSwitch({
    enabled, facts: { view: seen, speakingHere, starting: false, otherTab: false, carryOn: false },
    thisDeviceId: 'phone', situation, playableHere: true, musicHere: true, asking, serverNow: () => NOW, devicesPath: null, act: doing,
  });
  return <>{speaker.chip('page')}{speaker.chip('mini')}{speaker.sheet}</>;
}
const actions = (): SpeakerActions => ({ thisTab: vi.fn(), moveHere: vi.fn(), startHere: vi.fn(), moveTo: vi.fn(), startOn: vi.fn() });

// the device in hand is an iPhone, so it is "This phone"
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1';
beforeEach(() => { toasts.show.mockReset(); vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(IPHONE); });

describe('Play on, from the control to the music moving', () => {
  it('names where the music plays on Listen and in the mini player, and opens the list in one press', () => {
    render(<Harness seen={view('elsewhere', 'laptop', 'Tochi’s laptop')} act={actions()} />);
    expect(screen.getByTestId('speaker-line')).toHaveAccessibleName('Playing on Tochi’s laptop. Choose where the music plays');
    expect(screen.getByTestId('speaker-chip')).toHaveTextContent('Tochi’s laptop');
    fireEvent.click(screen.getByTestId('speaker-chip'));
    expect(screen.getByRole('dialog', { name: 'Play on' })).toBeInTheDocument();
    expect(screen.getByTestId('play-on-current')).toBeInTheDocument();
  });

  it('moves the music here from where it is, says so once the session does, and offers Move back', () => {
    const doing = actions();
    const shown = render(<Harness seen={view('elsewhere', 'laptop', 'Tochi’s laptop')} act={doing} />);
    fireEvent.click(screen.getByTestId('speaker-chip'));
    fireEvent.click(screen.getByRole('button', { name: /^Play here: This phone/ }));
    expect(doing.moveHere).toHaveBeenCalledTimes(1);
    // pressed is not moved: nothing is said yet, and the list stays open
    expect(toasts.show).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog', { name: 'Play on' })).toBeInTheDocument();
    shown.rerender(<Harness seen={view('here', 'phone', 'Safari on iPhone')} speakingHere act={doing} />);
    expect(toasts.show).toHaveBeenCalledTimes(1);
    const [words, options] = toasts.show.mock.calls[0];
    expect(words).toBe('Now playing on this phone. It carried on from the same place.');
    expect(screen.queryByRole('dialog', { name: 'Play on' })).toBeNull();
    // Move back asks the laptop to take it over again, from where it is now
    act(() => options.actions[0].run());
    expect(options.actions[0].label).toBe('Move back to Tochi’s laptop');
    expect(doing.moveTo).toHaveBeenCalledWith({ device_id: 'laptop', name: 'Tochi’s laptop' });
  });

  it('moves the music from here to another device, and the control says it is moving until it lands', () => {
    const doing = actions();
    const shown = render(<Harness seen={view('here', 'phone', 'Safari on iPhone')} speakingHere act={doing} />);
    fireEvent.click(screen.getByTestId('speaker-chip'));
    fireEvent.click(screen.getByRole('button', { name: /^Move there: Tochi’s laptop/ }));
    expect(doing.moveTo).toHaveBeenCalledWith({ device_id: 'laptop', name: 'Tochi’s laptop' });
    expect(screen.getByTestId('speaker-chip')).toHaveTextContent('Tochi’s laptop');
    expect(screen.getByTestId('speaker-line')).toHaveTextContent('Moving the music to Tochi’s laptop');
    shown.rerender(<Harness seen={view('elsewhere', 'laptop', 'Tochi’s laptop')} act={doing} />);
    expect(toasts.show.mock.calls[0][0]).toBe('Now playing on Tochi’s laptop. It carried on from the same place.');
    expect(toasts.show.mock.calls[0][1].actions[0].label).toBe('Move back here');
  });

  it('a device that does not answer: said on its row while the list is open, never as moved', () => {
    const doing = actions();
    const shown = render(<Harness seen={view('here', 'phone', 'Safari on iPhone')} speakingHere act={doing} />);
    fireEvent.click(screen.getByTestId('speaker-chip'));
    fireEvent.click(screen.getByRole('button', { name: /^Move there: Tochi’s laptop/ }));
    shown.rerender(<Harness seen={view('here', 'phone', 'Safari on iPhone')} speakingHere asking={{ phase: 'no_answer', device: 'Tochi’s laptop', deviceId: 'laptop' }} act={doing} />);
    expect(screen.getByTestId('play-on-told')).toHaveTextContent('Tochi’s laptop didn’t answer. Is SelectaDJ open on it?');
    expect(toasts.show).not.toHaveBeenCalled();
    // and the control no longer claims it is moving
    expect(screen.getByTestId('speaker-line')).toHaveTextContent('Playing on this phone');
  });

  it('the list closed meanwhile: a move that failed is said once in a notice', () => {
    const doing = actions();
    const shown = render(<Harness seen={view('here', 'phone', 'Safari on iPhone')} speakingHere act={doing} />);
    fireEvent.click(screen.getByTestId('speaker-chip'));
    fireEvent.click(screen.getByRole('button', { name: /^Move there: Tochi’s laptop/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    shown.rerender(<Harness seen={view('here', 'phone', 'Safari on iPhone')} speakingHere asking={{ phase: 'offline', device: 'Tochi’s laptop', deviceId: 'laptop' }} act={doing} />);
    expect(toasts.show).toHaveBeenCalledWith('Tochi’s laptop isn’t open right now. Open SelectaDJ on it.', { tone: 'problem' });
  });

  it('off (the flag): nothing is drawn, so the surfaces from before stand alone', () => {
    const { container } = render(<Harness enabled={false} seen={view('elsewhere', 'laptop', 'Tochi’s laptop')} act={actions()} />);
    expect(container).toBeEmptyDOMElement();
  });
});

// T-20261130-8953: Play opens this same list to choose where the music plays (ADR-0475 rule 4),
// with Make this my default, in place of the older Where should the music play? dialog
function Choosing({ act: doing, onChose, note = null }: { act: SpeakerActions; onChose: (device: { device_id: string; name: string }, makeDefault: boolean) => void; note?: string | null }) {
  const speaker = useSpeakerSwitch({
    enabled: true, facts: { view: view('none', null, null), speakingHere: false, starting: false, otherTab: false, carryOn: false },
    thisDeviceId: 'phone', situation: { ...situation, devices: situation.devices.map((device) => (device.device_id === 'laptop' ? { ...device, kind: 'laptop' as const } : device)) },
    playableHere: true, musicHere: true, asking: null, serverNow: () => NOW, devicesPath: null, act: doing, onChose,
  });
  return <><button type="button" onClick={() => speaker.choose(note)}>Play</button>{speaker.sheet}</>;
}

describe('Play opens Play on to choose', () => {
  it('offers Make this my default, starts the music on the device pressed and says what was chosen', () => {
    const doing = actions();
    const onChose = vi.fn();
    render(<Choosing act={doing} onChose={onChose} note="Your default speaker, Kitchen, isn’t open. Choose another for now." />);
    fireEvent.click(screen.getByRole('button', { name: 'Play' }));
    expect(screen.getByRole('dialog', { name: 'Play on' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: 'Where should the music play?' })).toBeNull();
    expect(screen.getByTestId('play-on-choose')).toHaveTextContent('Kitchen, isn’t open');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Make this my default' }));
    fireEvent.click(screen.getByRole('button', { name: /^Play there: Tochi’s laptop/ }));
    expect(doing.startOn).toHaveBeenCalledWith({ device_id: 'laptop', name: 'Tochi’s laptop' });
    expect(onChose).toHaveBeenCalledWith({ device_id: 'laptop', name: 'Tochi’s laptop' }, true);
  });

  it('a list opened from the control is not a choice: no default offer, nothing said back', () => {
    const onChose = vi.fn();
    function Plain() {
      const speaker = useSpeakerSwitch({
        enabled: true, facts: { view: view('none', null, null), speakingHere: false, starting: false, otherTab: false, carryOn: false },
        thisDeviceId: 'phone', situation, playableHere: true, musicHere: true, asking: null, serverNow: () => NOW, devicesPath: null, act: actions(), onChose,
      });
      return <>{speaker.chip('mini')}{speaker.sheet}</>;
    }
    render(<Plain />);
    fireEvent.click(screen.getByTestId('speaker-chip'));
    expect(screen.queryByTestId('play-on-default')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /^Play there: Tochi’s laptop/ }));
    expect(onChose).not.toHaveBeenCalled();
  });

  it('draws each device by its own kind (T-20261130-d2d9)', () => {
    render(<Choosing act={actions()} onChose={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Play' }));
    const marks = Array.from(document.querySelectorAll('.play-on-mark')).map((mark) => mark.getAttribute('data-kind'));
    expect(marks).toEqual(['phone', 'laptop']);
  });
});
