import { useCallback, useId, useRef, useState } from 'react';
import { confirmExtraUsage } from '../cloud/lucyUsage';
import { useFlags } from '../flags';
import { lucy, lucyTransport } from '../lucy/client';
import { useLucyHost } from '../lucy/LucyHost';
import { LucyFace } from '../lucy/face/LucyFace';
import { MOOD_TEXT } from '../lucy/face/moods';
import { startersFor } from '../lucy/pageStarters';
import { Drawer } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { useMediaQuery } from '../ui/useMediaQuery';
import { useReducedMotion } from '../ui/useReducedMotion';
import { Approve } from './LucyApprove';
import { Composer, speechRecognition } from './LucyComposer';
import type { ActionHandlers } from './LucyActionCard';
import { ProposalPane } from './LucyProposal';
import { Transcript } from './LucyTranscript';
import { contentKeyOf, useChatScroll } from './chatScroll';
import '../styles/lucy.css';
import '../styles/lucy-surfaces.css';

/** Slide-over Co-Pilot Drawer (desktop right pane / mobile bottom sheet) keeping `.mini`
 * playback controls live (`keepsChrome`) so Lucy works right beside whatever page you are on. */
export function LucyDrawer() {
  const on = useFlags();
  const host = useLucyHost();
  const still = useReducedMotion();
  const [tab, setTab] = useState<'chat' | 'mix'>('chat');
  // a phone's sheet keeps the chat's room: a small face, and none once the talk has begun
  const phone = useMediaQuery('(max-width: 760px)');
  const talking = host.view.messages.length > 0;
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const tabsId = useId();
  // the drawer's own box scrolls: it opens at the last exchange, your message goes to the top
  // when you send, and the newest part of Lucy's answer stays in view (chatScroll)
  const stream = useRef<HTMLDivElement | null>(null);
  const transcript = useRef<HTMLElement | null>(null);
  const transcriptRef = useCallback((node: HTMLElement | null) => { transcript.current = node; }, []);
  const theStream = useCallback(() => stream.current, []);
  const theTranscript = useCallback(() => transcript.current, []);
  const open = host.available && host.mode === 'drawer';
  const scroll = useChatScroll({
    scroller: theStream, log: theTranscript, contentKey: contentKeyOf(host.view, host.sending ? 'sending' : undefined),
    active: open && tab === 'chat', scope: host.conversationId ?? null, openAt: 'latest', ongoing: host.running,
    loaded: host.view.loaded,
  });

  if (!open) return null;

  const activeCtx = host.detachedContext ? null : host.pageContext;
  const starters = startersFor(activeCtx);
  const voice = !!host.status?.phases.voice && !!speechRecognition();
  const songCount = host.revision?.snapshot.songs.length ?? 0;

  const decide = async (id: string, decision: 'allow' | 'deny') => {
    await lucy.decide(id, decision);
  };

  const retry = async (turnId: string) => {
    if (!host.conversationId) return;
    await lucy.retry(host.conversationId, turnId);
  };

  const startPlaying = async () => {
    await host.refreshMix();
    await host.player.playFrom(0);
  };

  // lucy.actions: the cards press through the app's player; a stale one asks Lucy again here
  const send = (text?: string) => {
    scroll.sent();
    return host.send(text);
  };
  const actions: ActionHandlers | undefined = lucyTransport()
    ? { player: host.player, onUpdate: host.adoptAction, onAsk: (text) => send(text), readOnly: host.view.actionsReadOnly }
    : undefined;

  const drawerMood = host.mood === 'asleep' ? 'idle' : host.mood;

  return (
    <Drawer title="Lucy" onClose={host.close} keepsChrome className="lucy-drawer-overlay">
      <div className="lucy-drawer">
        <div className="lucy-drawer-head">
          <div className="lucy-drawer-identity">
            {phone && talking ? null : on('lucy.character') ? (
              <LucyFace size={phone ? 'pill' : 'card'} mood={drawerMood} awake beatHalo interactive />
            ) : (
              phone ? <Icon name="thread" size="compact" /> : <Icon name="thread" size="hero" />
            )}
            <div className="lucy-drawer-meta">
              <p className="lucy-drawer-status">{MOOD_TEXT[drawerMood]}</p>
              {activeCtx && (
                <span className="lucy-chip lucy-context-chip">
                  <span>{activeCtx.label}</span>
                  <button
                    type="button"
                    className="quiet lucy-chip-clear"
                    aria-label={`Stop using ${activeCtx.label}`}
                    onClick={host.detachContext}
                  >
                    <Icon name="close" size="compact" />
                  </button>
                </span>
              )}
            </div>
          </div>
          <div className="row wrap lucy-drawer-tools">
            {host.conversationId && (
              <button type="button" className="quiet" onClick={host.startNew}>New</button>
            )}
            {on('lucy.booth') && (
              <button type="button" className="quiet" onClick={host.openBooth}>Booth</button>
            )}
            <button type="button" className="quiet" onClick={host.openFullView}>Full view</button>
          </div>
        </div>

        <div className="lucy-drawer-tabs" role="tablist" aria-label="Lucy drawer views">
          <button
            id={`${tabsId}-chat`}
            type="button"
            role="tab"
            aria-selected={tab === 'chat'}
            onClick={() => setTab('chat')}
          >
            Chat
          </button>
          <button
            id={`${tabsId}-mix`}
            type="button"
            role="tab"
            aria-selected={tab === 'mix'}
            onClick={() => setTab('mix')}
          >
            Your mix
            {songCount > 0 && <span className="lucy-tab-count" aria-hidden="true">{songCount}</span>}
          </button>
        </div>

        {tab === 'chat' ? (
          <div className="lucy-drawer-chat">
            <div className="lucy-drawer-stream" ref={stream}>
              <Transcript
                rootRef={transcriptRef}
                scrollTail={scroll.spacerRef}
                view={host.view}
                still={still}
                pending={
                  host.sending
                    ? { conversation: host.conversationId, text: host.draft, state: 'sending' }
                    : null
                }
                canBranch={false}
                onBranch={async () => {}}
                onRetry={retry}
                onDecide={decide}
                actions={actions}
                onEdit={lucyTransport() ? (text) => host.setDraft(text) : undefined}
                onOlder={host.older}
                onExtra={host.usageRequest ? () => confirmExtraUsage(host.usageRequest!) : undefined}
                onRate={lucyTransport() ? async (id, rating) => { await lucy.rate(id, rating); } : undefined}
                empty={(
                  <div className="lucy-drawer-empty">
                    <p>
                      <b>{activeCtx ? `Working right beside ${activeCtx.label}.` : 'Ask Lucy anything about your music or mix.'}</b>{' '}
                      Nothing changes or plays until you approve it.
                    </p>
                    <div className="lucy-drawer-starters" role="group" aria-label="Suggested prompts for this page">
                      {starters.map((chip) => (
                        <button
                          key={chip.label}
                          type="button"
                          className="lucy-starter-chip"
                          aria-disabled={host.sending || undefined}
                          onClick={() => { if (!host.sending) void send(chip.prompt); }}
                        >
                          {chip.label}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              />
            </div>
            <div
              className="lucy-drawer-composer"
              onFocus={() => host.setComposing(true)}
              onBlur={() => host.setComposing(false)}
            >
              {scroll.fresh > 0 && <button type="button" className="lucy-new feel-pop" onClick={scroll.jump}>New messages ({scroll.fresh})</button>}
              <Composer
                value={host.draft}
                onChange={host.setDraft}
                onSend={() => void send()}
                onStop={host.stop}
                running={host.running && !!host.conversationId}
                sending={host.sending}
                blocked=""
                problem={host.sendError ? `Not sent. ${host.sendError}` : ''}
                voice={voice}
                boxRef={boxRef}
              />
            </div>
          </div>
        ) : (
          <div className="lucy-drawer-mix">
            <ProposalPane
              proposal={host.view.proposal}
              revision={host.revision}
              phases={host.status?.phases ?? null}
              selection={null}
              onAsk={(_sel, label) => {
                host.setDraft(`About ${label}: `);
                setTab('chat');
                boxRef.current?.focus();
              }}
              adopt={host.adopt}
              reload={host.reload}
              fillComposer={(prompt) => {
                host.setDraft(prompt);
                setTab('chat');
                boxRef.current?.focus();
              }}
              prompts={host.status?.suggestions}
              approve={(shown, isCurrent) => (
                <Approve
                  revision={shown}
                  isCurrent={isCurrent}
                  blocked={host.status?.phases.commit === false ? 'Saving is turned off.' : ''}
                  seen={host.view.commits}
                  onStale={host.reload}
                  startPlaying={startPlaying}
                />
              )}
            />
          </div>
        )}
      </div>
    </Drawer>
  );
}
