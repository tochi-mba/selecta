import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CUTOVER_NOTICE_PREFIX, CutoverNotice } from './CutoverNotice';

afterEach(() => { localStorage.clear(); vi.restoreAllMocks(); });

describe('cutover notice (BF-0465-04)', () => {
  it('says calmly, in one line, what is still theirs and the one thing that changed', () => {
    render(<CutoverNotice accountId="acct-1" />);
    const note = screen.getByRole('status');
    expect(note.tagName).toBe('P');
    expect(screen.queryByRole('region')).toBeNull();
    expect(note).toHaveTextContent('Your cloud library, your mixes and your plan are all still here.');
    // Make a Mix did change (cloud.one_shell), so the note never says everything works as it did
    expect(note).toHaveTextContent('Make a Mix is now the same mixer every account has.');
    expect(note).not.toHaveTextContent('as before');
    expect(note.textContent).not.toMatch(/deprecat|legacy|days left|deadline|countdown|soon|must|will be removed|retire/i);
  });

  it('stays dismissed for that account once dismissed', async () => {
    const { unmount } = render(<CutoverNotice accountId="acct-1" />);
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByRole('status')).toBeNull();
    expect(localStorage.getItem(`${CUTOVER_NOTICE_PREFIX}acct-1`)).toBe('dismissed');
    unmount();
    render(<CutoverNotice accountId="acct-1" />);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('is per account', async () => {
    localStorage.setItem(`${CUTOVER_NOTICE_PREFIX}acct-1`, 'dismissed');
    render(<CutoverNotice accountId="acct-2" />);
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(localStorage.getItem(`${CUTOVER_NOTICE_PREFIX}acct-2`)).toBe('dismissed');
  });

  it('still shows and dismisses when storage throws', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked'); });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked'); });
    render(<CutoverNotice accountId="acct-3" />);
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByRole('status')).toBeNull();
  });
});
