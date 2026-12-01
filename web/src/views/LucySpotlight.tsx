import { FormEvent, useRef } from 'react';
import { useFlags } from '../flags';
import { useLucyHost } from '../lucy/LucyHost';
import { LucyFace } from '../lucy/face/LucyFace';
import { MOOD_TEXT } from '../lucy/face/moods';
import { startersFor } from '../lucy/pageStarters';
import { Dialog } from '../ui/controls';
import { Icon } from '../ui/Icon';
import '../styles/lucy.css';
import '../styles/lucy-surfaces.css';

/** Fast zero-chrome Spotlight Quick-Ask (Shift+L or Command Palette).
 * Opens with Lucy's 44px face watching you type, 3 page-aware quick chips,
 * and an inline reply preview so quick DJ questions never take you off your page. */
export function LucySpotlight() {
  const on = useFlags();
  const host = useLucyHost();
  const inputRef = useRef<HTMLInputElement>(null);

  if (!host.available || host.mode !== 'spotlight') return null;

  const activeCtx = host.detachedContext ? null : host.pageContext;
  const starters = startersFor(activeCtx);
  const latestAssistant = [...host.view.messages].reverse().find((m) => m.role === 'assistant');

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!host.draft.trim() || host.sending) return;
    void host.send();
  };

  return (
    <Dialog title="Ask Lucy" onClose={host.close} className="lucy-spotlight-dialog">
      <div className="lucy-spotlight">
        <div className="lucy-spotlight-head">
          {on('lucy.character') ? (
            <LucyFace
              size="compact"
              mood={host.mood === 'asleep' ? 'attentive' : host.mood}
              awake
              beatHalo
              interactive
            />
          ) : (
            <Icon name="thread" size="hero" />
          )}
          <div className="lucy-spotlight-meta">
            <p className="lucy-spotlight-status">{MOOD_TEXT[host.mood === 'asleep' ? 'attentive' : host.mood]}</p>
            {activeCtx && (
              <span className="lucy-chip lucy-context-chip">
                <span>{activeCtx.label}</span>
                <button type="button" className="quiet lucy-chip-clear" aria-label={`Stop using ${activeCtx.label}`} onClick={host.detachContext}>
                  <Icon name="close" size="compact" />
                </button>
              </span>
            )}
          </div>
        </div>

        <form className="lucy-spotlight-form" onSubmit={submit}>
          <input
            ref={inputRef}
            type="text"
            className="lucy-spotlight-input"
            data-autofocus
            value={host.draft}
            placeholder="Ask Lucy to bridge a jump, steer the mix, or dig in your library…"
            aria-label="Quick message to Lucy"
            onFocus={() => host.setComposing(true)}
            onBlur={() => host.setComposing(false)}
            onChange={(event) => host.setDraft(event.target.value)}
          />
          {host.running ? (
            <button type="button" className="primary" onClick={() => void host.stop()}>Stop</button>
          ) : (
            <button
              type="submit"
              className="primary"
              aria-disabled={!host.draft.trim() || host.sending || undefined}
              aria-busy={host.sending || undefined}
              data-working={host.sending || undefined}
            >
              {host.sending ? 'Sending…' : 'Ask'}
            </button>
          )}
        </form>

        {host.sendError && <p className="warn lucy-spotlight-error" role="alert">{host.sendError}</p>}

        <div className="lucy-spotlight-starters" role="group" aria-label="Quick actions for this page">
          {starters.map((chip) => (
            <button
              key={chip.label}
              type="button"
              className="lucy-starter-chip"
              aria-disabled={host.sending || undefined}
              onClick={() => { if (!host.sending) void host.send(chip.prompt); }}
            >
              {chip.label}
            </button>
          ))}
        </div>

        {latestAssistant && (
          <div className="lucy-spotlight-answer">
            <p className="lucy-spotlight-reply" dir="auto">{latestAssistant.content}</p>
            <div className="row wrap lucy-spotlight-actions">
              <button type="button" className="primary" onClick={() => host.openDrawer()}>
                {host.view.proposal && !Object.values(host.view.commits).some((c) => c.status === 'committed') ? 'Review proposal' : 'Continue in drawer'}
              </button>
              <button type="button" className="quiet" onClick={host.openFullView}>Open full Lucy</button>
            </div>
          </div>
        )}

        {!latestAssistant && (
          <div className="row wrap lucy-spotlight-foot">
            <button type="button" className="quiet" onClick={() => host.openDrawer()}>Open drawer (L)</button>
            {on('lucy.booth') && (
              <button type="button" className="quiet" onClick={host.openBooth}>DJ Booth voice</button>
            )}
            <button type="button" className="quiet" onClick={host.openFullView}>Full workspace</button>
          </div>
        )}
      </div>
    </Dialog>
  );
}
