import { useEffect, useRef, useState } from 'react';
import { useFlags } from '../flags';
import { lucyTransport } from '../lucy/client';
import { useLucyHost } from '../lucy/LucyHost';
import { LucyFace } from '../lucy/face/LucyFace';
import { MOOD_TEXT } from '../lucy/face/moods';
import { Workspace } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { Meter } from '../ui/Meter';
import { ActionCard, type ActionHandlers } from './LucyActionCard';
import { speechRecognition } from './LucyComposer';
import '../styles/lucy.css';
import '../styles/lucy-surfaces.css';

const BOOTH_STEERS = [
  { label: 'Lift the energy', prompt: 'Keep what is playing now, then ramp up the energy smoothly over the next 20 minutes.' },
  { label: 'Bridge rough jump', prompt: 'Check the upcoming transition and insert a smooth tempo and key bridge if it is rough.' },
  { label: 'Chill it down', prompt: 'Keep the current song playing, then ease the next 20 minutes into warmer, calmer tracks.' },
  { label: 'Extend +30 min', prompt: 'Extend the end of this mix by 30 more minutes matching the current vibe with no repeats.' },
];

/** Hands-free DJ Booth & Party Mode overlay: big beat-reactive Lucy face, oversized voice trigger,
 * 4 thumb-friendly steer chips, and high-contrast confirmation controls for dark rooms. */
export function LucyBooth() {
  const on = useFlags();
  const host = useLucyHost();
  const [listening, setListening] = useState(false);
  const [heard, setHeard] = useState('');
  const [voiceNote, setVoiceNote] = useState('');
  const recRef = useRef<{ stop(): void; abort(): void } | null>(null);

  useEffect(() => () => {
    recRef.current?.abort();
    recRef.current = null;
  }, []);

  if (!host.available || !on('lucy.booth') || host.mode !== 'booth') return null;

  const canSpeak = Boolean(speechRecognition());
  const activeCtx = host.detachedContext ? null : host.pageContext;
  const latestAssistant = [...host.view.messages].reverse().find((m) => m.role === 'assistant');

  const toggleVoice = () => {
    if (listening) {
      recRef.current?.stop();
      setListening(false);
      return;
    }
    const Ctor = speechRecognition();
    if (!Ctor) {
      setVoiceNote('This browser has no voice input. Pick a quick move below.');
      return;
    }
    const rec = new Ctor();
    rec.lang = navigator.language || 'en-GB';
    rec.interimResults = true;
    rec.continuous = false;
    recRef.current = rec;
    setVoiceNote('');
    setHeard('');
    setListening(true);
    host.setComposing(true);
    let finalWords = '';
    rec.onresult = (event) => {
      const pieces: string[] = [];
      for (let i = 0; i < event.results.length; i += 1) {
        pieces.push(event.results[i][0]?.transcript ?? '');
      }
      finalWords = pieces.join(' ').trim();
      setHeard(finalWords);
    };
    rec.onerror = (event) => {
      setListening(false);
      host.setComposing(false);
      const refused = event.error === 'not-allowed' || event.error === 'service-not-allowed';
      setVoiceNote(refused
        ? 'The microphone is off for SelectaDJ. Allow it in your browser\'s site settings, or pick a quick move below.'
        : 'Could not hear that. Tap again or pick a quick move below.');
    };
    rec.onend = () => {
      setListening(false);
      host.setComposing(false);
      if (finalWords) {
        void host.send(finalWords);
      }
    };
    try {
      rec.start();
    } catch {
      setListening(false);
      host.setComposing(false);
    }
  };

  const boothMood = listening ? 'attentive' : host.mood === 'asleep' ? 'idle' : host.mood;
  // one lime button at a time: a proposal waiting for review outranks talking again
  const awaitingReview = Boolean(host.view.proposal)
    && !Object.values(host.view.commits).some((c) => c.status === 'committed');
  // lucy.actions: what Lucy asks to do waits here too, and the latest answer's cards stay for Undo
  const latestTurn = latestAssistant?.turn ?? null;
  const boothActions = on('lucy.actions') && lucyTransport()
    ? host.view.actions.filter((action) => action.status === 'pending' || action.status === 'applying' || (!!latestTurn && action.turn_id === latestTurn))
    : [];
  // a card waiting for its press holds the one lime button
  const actionWaiting = boothActions.some((action) => action.status === 'pending');
  const handlers: ActionHandlers = { player: host.player, onUpdate: host.adoptAction, onAsk: (text) => host.send(text), readOnly: host.view.actionsReadOnly };

  return (
    <Workspace title="Lucy DJ Booth" onClose={host.close}>
      <div className="lucy-booth">
        <div className="lucy-booth-dots" aria-hidden="true" />
        <div className="lucy-booth-stage">
          {on('lucy.character') ? (
            <LucyFace size="stage" mood={boothMood} awake beatHalo interactive />
          ) : (
            <Icon name="thread" size="hero" />
          )}
          <p className="lucy-booth-mood">
            {listening ? 'Listening… speak your move' : MOOD_TEXT[boothMood]}
          </p>
          {activeCtx?.playingTitle && (
            <p className="lucy-booth-now">
              Now playing: <strong dir="auto">{activeCtx.playingTitle}</strong>
              {activeCtx.nextSongTitle ? ` · Next: ${activeCtx.nextSongTitle}` : ''}
            </p>
          )}
          {heard && <p className="lucy-booth-heard" dir="auto">“{heard}”</p>}
          {host.running && <Meter showLabel={false} label="Lucy is working" />}
          {latestAssistant && !host.running && (
            <p className="lucy-booth-reply" dir="auto">{latestAssistant.content}</p>
          )}
          {voiceNote && <p className="hint">{voiceNote}</p>}
          {host.sendError && <p className="warn" role="alert">{host.sendError}</p>}
        </div>

        <div className="lucy-booth-controls">
          {canSpeak && (
            <button
              type="button"
              className={`lucy-booth-mic${listening ? ' is-listening' : awaitingReview || actionWaiting ? '' : ' primary'}`}
              aria-pressed={listening}
              onClick={toggleVoice}
            >
              <Icon name="mic" size="standard" />
              <span>{listening ? 'Tap to finish' : 'Tap to talk to Lucy'}</span>
            </button>
          )}

          {boothActions.length > 0 && (
            <div className="lucy-booth-actions" role="group" aria-label="What Lucy asks to do">
              {boothActions.map((action) => <ActionCard key={action.id} action={action} handlers={handlers} inBooth />)}
            </div>
          )}

          {awaitingReview && (
            <div className="lucy-booth-confirm">
              <button type="button" className={`${actionWaiting ? '' : 'primary '}lucy-booth-review`} onClick={() => host.openDrawer()}>
                Review &amp; apply proposal ({host.revision?.snapshot.songs.length ?? 0} songs)
              </button>
            </div>
          )}

          <div className="lucy-booth-steers" role="group" aria-label="Quick live DJ moves">
            {BOOTH_STEERS.map((steer) => (
              <button
                key={steer.label}
                type="button"
                className="lucy-booth-chip"
                disabled={host.running || host.sending}
                onClick={() => void host.send(steer.prompt)}
              >
                {steer.label}
              </button>
            ))}
          </div>

          <div className="row wrap lucy-booth-foot">
            {host.running && (
              <button type="button" className="quiet" onClick={() => void host.stop()}>Stop Lucy</button>
            )}
            <button type="button" className="quiet" onClick={() => host.openDrawer()}>Switch to drawer</button>
            <button type="button" className="quiet" onClick={host.openFullView}>Full workspace</button>
          </div>
        </div>
      </div>
    </Workspace>
  );
}
