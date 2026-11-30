import { useFlags } from '../flags';
import { useLucyHost } from '../lucy/LucyHost';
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
