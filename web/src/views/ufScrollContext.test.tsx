import { act, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clearToasts, showProblem, Toaster } from '../ui/toasts';
import { useAnnouncer } from './LucyTranscript';

// UF-0387-07's scrolling rules (your place is never taken while you read; a finished conversation
// opens at its top; new parts are counted until you ask for them) are chatScroll.test.tsx's now.
describe('UF-0387-07 updates never take away your place', () => {
  let scrollTo: ReturnType<typeof vi.fn>;
  const real = window.scrollTo;

  beforeEach(() => {
    scrollTo = vi.fn();
    window.scrollTo = scrollTo as unknown as typeof window.scrollTo;
  });
  afterEach(() => {
    window.scrollTo = real;
    clearToasts();
  });

  it('shows an error that arrives meanwhile without taking focus from what you were doing', () => {
    render(
      <>
        <button>Keep working</button>
        <Toaster />
      </>,
    );
    const working = screen.getByRole('button', { name: 'Keep working' });
    working.focus();
    act(() => {
      showProblem('Couldn’t save that.');
    });
    expect(screen.getByRole('alert')).toHaveTextContent('Couldn’t save that.');
    expect(working).toHaveFocus();
    expect(scrollTo).not.toHaveBeenCalled();
  });
});

describe('UF-0388-07 a long stream is announced at most once every two seconds', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('gathers many updates into one sentence, and holds the next until two seconds have passed', () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useAnnouncer());
    act(() => {
      for (let i = 0; i < 20; i += 1) result.current.say(['Lucy is writing']);
      result.current.say(['Rendering 3 of 8']);
    });
    act(() => {
      vi.advanceTimersByTime(0);
    });
    expect(result.current.words).toBe('Lucy is writing. Rendering 3 of 8.');

    act(() => {
      result.current.say(['Done']);
      vi.advanceTimersByTime(1000);
    });
    expect(result.current.words).toBe('Lucy is writing. Rendering 3 of 8.');
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(result.current.words).toBe('Done.');
  });
});
