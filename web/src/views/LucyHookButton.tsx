import { useFlags } from '../flags';
import { hookWords, useLucyHooks } from '../lucy/hooks';
import { useLucyHost, useLucyPageContext } from '../lucy/LucyHost';
import { LucyFace } from '../lucy/face/LucyFace';
import type { LucyPageContext } from '../lucy/pageStarters';
import { Icon } from '../ui/Icon';
import '../styles/lucy.css';
import '../styles/lucy-surfaces.css';

/** Lightweight inline contextual hook ("Bridge this jump with Lucy", "Diagnose seam",
 * "Sequence selected", "Weave requests") that opens the Co-Pilot Drawer pre-seeded with
 * live page context without navigating away or disturbing audio. */
export function LucyHookButton({
  label,
  prompt,
  context,
  className,
}: {
  label: string;
  prompt: string;
  context?: LucyPageContext | null;
  className?: string;
}) {
  const on = useFlags();
  const host = useLucyHost();

  if (!host.available) return null;

  return (
    <button
      type="button"
      className={`quiet lucy-hook-btn${className ? ` ${className}` : ''}`}
      onClick={() => host.openDrawer({ prompt, context })}
    >
      {on('lucy.character') ? (
        <LucyFace size="pill" mood="asleep" awake={false} className="lucy-hook-face" />
      ) : (
        <Icon name="thread" size="compact" />
      )}
      <span>{label}</span>
    </button>
  );
}

/** A page's own "Ask Lucy here" buttons (flag `lucy.page_hooks`). The page's context goes to Lucy,
 * and up to two buttons show when the server's gate says they fit what is on the page
 * (`src/selecta/lucy/hooks.py`). Off: nothing renders, the page sends no context, and the page
 * closes up around where the buttons were. */
export function LucyPageHooks({ context, className }: { context: LucyPageContext | null; className?: string }) {
  const on = useFlags();
  const host = useLucyHost();
  const enabled = on('lucy.page_hooks');
  useLucyPageContext(context, enabled);
  const ids = useLucyHooks(context, enabled && host.available);
  if (!context || !enabled) return null;
  const shown = ids.flatMap((id) => {
    const words = hookWords(id, context);
    return words ? [{ id, ...words }] : [];
  });
  if (!shown.length) return null;
  return (
    <div className={`row wrap lucy-page-hooks${className ? ` ${className}` : ''}`} role="group" aria-label="Ask Lucy here">
      {shown.map((hook) => (
        <LucyHookButton key={hook.id} label={hook.label} prompt={hook.prompt} context={context} />
      ))}
    </div>
  );
}
