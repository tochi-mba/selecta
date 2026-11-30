import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { afterEach, describe, expect, it } from 'vitest';
import { NoticeStack } from './NoticeStack';
import { setNoticeTally, StatusNotes } from './StatusNotes';

// cloud.status_line: one notice line floats over the page, the rest wait behind a count in the
// top bar, and a line can be set aside. (statusLine.css keeps the banner slot at no height, so the
// page under it never moves; the harness page `?page=speaker&notes=1` shows it.)

afterEach(() => { setNoticeTally({ waiting: 0 }); });

const expanded = () => document.querySelector('[data-notice-expanded]');

function Frame({ connection = true }: { connection?: boolean }) {
  return (
    <>
      <header data-testid="bar"><StatusNotes /></header>
      <div className="shell-banners" data-testid="banners">
        <NoticeStack line
          playback={<><p>The laptop asked to play here.</p>{connection ? <p>SelectaDJ’s service isn’t answering.</p> : <p hidden />}</>}
          info={<p>Live updates are paused on this network.</p>}
        />
      </div>
    </>
  );
}

describe('notices that never move the page (cloud.status_line)', () => {
  it('shows one line, counts the rest in the top bar, and shows them on a press', async () => {
    render(<Frame />);
    expect(expanded()).toHaveTextContent('The laptop asked to play here.');
    // no "more notes" button in the banner: the count lives in the top bar
    expect(screen.queryByRole('button', { name: /more note/ })).toBeNull();
    const count = screen.getByRole('button', { name: '2 notes' });
    expect(count).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(count);
    expect(screen.getByRole('button', { name: 'Hide 2 notes' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('banners').querySelector('[data-notice-open]')).not.toBeNull();
  });

  it('sets the open line aside: the next one takes its place, and the set-aside one waits in the count', async () => {
    render(<Frame />);
    await userEvent.click(screen.getByRole('button', { name: 'Set this note aside' }));
    expect(expanded()).toHaveTextContent('SelectaDJ’s service isn’t answering.');
    expect(screen.getByText('The laptop asked to play here.')).toHaveAttribute('data-notice-folded');
    expect(screen.getByRole('button', { name: '2 notes' })).toBeInTheDocument();
  });

  it('a set-aside note that goes away and comes back is news again', async () => {
    function Flapping() {
      const [shown, setShown] = useState(true);
      return <><button onClick={() => setShown((was) => !was)}>flip</button><div className="shell-banners"><NoticeStack line playback={<p hidden={!shown}>SelectaDJ’s service isn’t answering.</p>} /></div></>;
    }
    render(<Flapping />);
    await userEvent.click(screen.getByRole('button', { name: 'Set this note aside' }));
    expect(expanded()).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'flip' }));
    await userEvent.click(screen.getByRole('button', { name: 'flip' }));
    await act(async () => { await Promise.resolve(); });
    expect(expanded()).toHaveTextContent('SelectaDJ’s service isn’t answering.');
  });

  it('nothing waiting: no count in the top bar', () => {
    render(<><StatusNotes /><div className="shell-banners"><NoticeStack line playback={<p>Only one note.</p>} /></div></>);
    expect(screen.queryByTestId('status-notes')).toBeNull();
  });
});
