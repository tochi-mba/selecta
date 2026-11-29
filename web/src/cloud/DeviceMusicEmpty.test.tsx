import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { EITHER_WAY, ListenEmpty, MixesEmpty, TOO_FEW_TO_MIX } from './DeviceMusicEmpty';

describe('MixesEmpty library-check count (BF-0463-04)', () => {
  it('updates the count silently: no live region, so milestones stay with the import announcer', () => {
    const { container, rerender } = render(<MixesEmpty connected={3} checking={{ checked: 1, total: 3 }} />);
    const count = screen.getByText(/1 of 3 songs checked\./);
    expect(screen.queryByRole('status')).toBeNull();
    expect(count).not.toHaveAttribute('role');
    expect(count).not.toHaveAttribute('aria-live');
    expect(count).not.toHaveAttribute('aria-atomic');
    expect(container.querySelector('[aria-live], [role="status"], [role="alert"], [role="log"]')).toBeNull();
    const link = screen.getByRole('link', { name: 'See your library' });
    link.focus();

    rerender(<MixesEmpty connected={3} checking={{ checked: 2, total: 3 }} />);

    // the visual count still moves, in the same paragraph, and focus stays put
    expect(screen.getByText(/2 of 3 songs checked\./)).toBe(count);
    expect(container.querySelector('[aria-live], [role="status"]')).toBeNull();
    expect(link).toHaveFocus();
  });
});

// An account with Cloud storage on beside music on its devices (library.places) is offered both
// ways in, and is asked to choose again only the songs kept on devices; an account whose music is
// all on its devices reads exactly what it read before.
describe('the empty Make a Mix and Listen, by where the account keeps its music', () => {
  it('music on devices only: connect a folder, as before', () => {
    render(<MixesEmpty connected={0} />);
    expect(screen.getByRole('heading', { name: 'Connect your music to make a mix' })).toBeInTheDocument();
    expect(screen.getByText('Pick the songs on this device and SelectaDJ turns them into a mix. Your files stay where they are.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Connect music' })).toHaveAttribute('href', '/library');
    expect(screen.queryByRole('link', { name: 'Upload music' })).toBeNull();
    expect(screen.queryByText(/cloud library/)).toBeNull();
  });

  it('music on devices only: songs chosen before are asked for again, every one of them', () => {
    render(<ListenEmpty connected={12} playable={0} />);
    expect(screen.getByRole('heading', { name: 'Choose your music again to listen' })).toBeInTheDocument();
    expect(screen.getByText(/choose your 12 songs again/)).toBeInTheDocument();
  });

  it('Cloud storage on, nothing added yet: a folder is never the only way in', () => {
    render(<MixesEmpty connected={0} places={{ toChoose: 0, upload: '/upload' }} />);
    expect(screen.getByRole('heading', { name: 'Add your music to make a mix' })).toBeInTheDocument();
    expect(screen.getByText(`${EITHER_WAY} SelectaDJ turns them into a mix.`)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Add music' })).toHaveAttribute('href', '/library');
    expect(screen.getByRole('link', { name: 'Upload music' })).toHaveAttribute('href', '/upload');
    // the first of the three steps is no longer called Connect music
    expect(screen.getByRole('list', { name: 'Steps to a playing mix' })).toHaveTextContent('Add music');
    expect(screen.getByRole('list', { name: 'Steps to a playing mix' })).not.toHaveTextContent('Connect music');
  });

  it('Cloud storage on: only the songs kept on devices are asked for again', () => {
    // 31 songs in the library, one of them in the cloud library: 30 need choosing here, never 31
    render(<MixesEmpty connected={31} places={{ toChoose: 30, upload: '/upload' }} />);
    expect(screen.getByRole('heading', { name: 'Choose your music again to make a mix' })).toBeInTheDocument();
    expect(screen.getByText(/choose your 30 songs again/)).toBeInTheDocument();
    expect(screen.queryByText(/31 songs/)).toBeNull();
  });

  it('Cloud storage on, one song in the cloud library: nothing is asked for again, more songs are', () => {
    render(<ListenEmpty connected={1} playable={1} places={{ toChoose: 0, upload: '/upload' }} />);
    expect(screen.getByRole('heading', { name: 'Add more songs to start listening' })).toBeInTheDocument();
    expect(screen.getByText(TOO_FEW_TO_MIX)).toBeInTheDocument();
    expect(screen.queryByText(/lets go of your music/)).toBeNull();
    expect(screen.getByRole('link', { name: 'Upload music' })).toBeInTheDocument();
  });

  it('songs still stored but uploading taken away: the right count, and no Upload music', () => {
    render(<MixesEmpty connected={5} places={{ toChoose: 4, upload: null }} />);
    expect(screen.getByText(/choose your 4 songs again/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Connect music' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Upload music' })).toBeNull();
  });

  it('no music on devices: uploading only, and no word about a device or a folder', () => {
    const { container } = render(<MixesEmpty connected={0} cloudOnly={{ upload: '/upload' }} />);
    expect(screen.getByRole('heading', { name: 'Upload songs to make a mix' })).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/this device|this browser|folder|Connect music/i);
  });
});
