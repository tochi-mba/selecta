import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { COPIED_MS, COPY_REFUSED, CopyButton } from './CopyButton';
import { clearToasts, Toaster } from './toasts';

/** T-20261125-ceb9: one copy action, which says it copied only after the clipboard really took it. */

function clipboard(writeText: ((text: string) => Promise<void>) | undefined) {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: writeText ? { writeText } : undefined });
}

afterEach(() => {
  act(() => clearToasts());
  clipboard(undefined);
  vi.useRealTimers();
});

describe('CopyButton', () => {
  it('copies what it was given, then turns its mark into a tick and says Copied in the same slot', async () => {
    const writeText = vi.fn(async (_text: string) => {});
    clipboard(writeText);
    let words = 'first';
    render(<CopyButton text={() => words}>Copy link</CopyButton>);
    const button = screen.getByRole('button', { name: 'Copy link' });
    expect(button).not.toHaveAttribute('data-copied');
    expect(button.querySelector('.copy-mark .ui-icon')).not.toBeNull();
    expect(button.querySelector('.copy-tick')).not.toBeNull();
    words = 'read at the press';
    await act(async () => { fireEvent.click(button); });
    expect(writeText).toHaveBeenCalledWith('read at the press');
    expect(button).toHaveAttribute('data-copied', 'true');
    expect(button).toHaveAccessibleName('Copied');
    // the words that are not true hold their room as drawn text only
    const slots = button.querySelectorAll('.action-labels > span');
    expect(slots).toHaveLength(2);
    expect((slots[0] as HTMLElement).dataset.label).toBe('Copy link');
    expect(slots[0].textContent).toBe('');
  });

  it('offers to copy again after a moment', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    clipboard(async () => {});
    render(<CopyButton text="words" aria-label="Copy this answer" />);
    const button = screen.getByRole('button', { name: 'Copy this answer' });
    await act(async () => { fireEvent.click(button); });
    expect(button).toHaveAttribute('data-copied', 'true');
    // a page's own name stays put; the visible words are what change
    expect(button).toHaveAccessibleName('Copy this answer');
    expect(button).toHaveTextContent('Copied');
    act(() => { vi.advanceTimersByTime(COPIED_MS); });
    expect(button).not.toHaveAttribute('data-copied');
    expect(button).toHaveTextContent('Copy');
  });

  it('never says Copied when the browser refuses, and says what to do instead', async () => {
    clipboard(async () => { throw new Error('Document is not focused.'); });
    render(<><Toaster /><CopyButton text="words" refused="Couldn’t copy the link. Select it and copy it yourself.">Copy link</CopyButton></>);
    const button = screen.getByRole('button', { name: 'Copy link' });
    await act(async () => { fireEvent.click(button); });
    expect(button).not.toHaveAttribute('data-copied');
    expect(button).toHaveAccessibleName('Copy link');
    expect(await screen.findByText('Couldn’t copy the link. Select it and copy it yourself.')).toBeInTheDocument();
  });

  it('says the same where the page has no clipboard at all', async () => {
    render(<><Toaster /><CopyButton text="words" /></>);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Copy' })); });
    expect(await screen.findByText(COPY_REFUSED)).toBeInTheDocument();
  });
});
