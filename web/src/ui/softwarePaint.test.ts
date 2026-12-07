import { afterEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { markSoftwarePaint } from './softwarePaint';

/** What the browser answers when asked for WebGL that needs a graphics card. */
function answers(context: object | null) {
  return vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => context as RenderingContext | null);
}

describe('software paint', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    delete document.documentElement.dataset.paint;
    setFlags({});
  });

  it('marks the page when the browser refuses WebGL for a performance caveat', () => {
    const asked = answers(null);
    const stop = markSoftwarePaint();
    expect(asked).toHaveBeenCalledWith('webgl', { failIfMajorPerformanceCaveat: true });
    expect(document.documentElement.dataset.paint).toBe('software');
    stop();
    expect(document.documentElement.dataset.paint).toBeUndefined();
  });

  it('leaves the page alone when a graphics card draws it, and gives the context back', () => {
    const lose = vi.fn();
    answers({ getExtension: (name: string) => (name === 'WEBGL_lose_context' ? { loseContext: lose } : null) });
    markSoftwarePaint();
    expect(document.documentElement.dataset.paint).toBeUndefined();
    expect(lose).toHaveBeenCalledOnce();
  });

  it('does nothing with app.auto_low_motion off', () => {
    setFlags({ 'app.auto_low_motion': false });
    const asked = answers(null);
    markSoftwarePaint();
    expect(asked).not.toHaveBeenCalled();
    expect(document.documentElement.dataset.paint).toBeUndefined();
  });
});
