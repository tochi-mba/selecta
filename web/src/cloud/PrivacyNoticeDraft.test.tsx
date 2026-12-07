import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import cloud from '../../../src/selecta/flags/cloud.json' with { type: 'json' };
import { openPoints, PRIVACY_DRAFT_FLAG, PrivacyNoticeDraft, showsPrivacyDraft } from './PrivacyNoticeDraft';
import { DRAFT_BANNER, PRIVACY_NOTICE_DRAFT } from './privacyNoticeDraftText';

// SC-0412-01: the privacy notice is a draft pending legal review. It is in the app only behind an
// off-by-default flag, says plainly that it is a draft and not in force, and covers what the
// notice must list: data, purposes and lawful bases, retention, processors and transfers, cookies
// and rights.

afterEach(cleanup);

describe('the draft privacy notice', () => {
  it('is off by default and needs an explicit true to show', () => {
    expect((cloud.flags as Record<string, { default?: boolean }>)[PRIVACY_DRAFT_FLAG].default).toBe(false);
    expect(showsPrivacyDraft(undefined)).toBe(false);
    expect(showsPrivacyDraft({})).toBe(false);
    expect(showsPrivacyDraft({ [PRIVACY_DRAFT_FLAG]: false })).toBe(false);
    expect(showsPrivacyDraft({ [PRIVACY_DRAFT_FLAG]: true })).toBe(true);
  });

  it('says it is a draft pending legal review before anything else', () => {
    expect(DRAFT_BANNER).toMatch(/^Draft pending legal review\./);
    expect(DRAFT_BANNER).toContain('not published');
    render(<PrivacyNoticeDraft />);
    expect(screen.getByRole('note')).toHaveTextContent(DRAFT_BANNER);
    expect(screen.getByRole('heading', { name: 'Privacy notice' })).toBeInTheDocument();
  });

  it('covers every part the notice must list', () => {
    const headings = PRIVACY_NOTICE_DRAFT.map((section) => section.heading);
    expect(headings).toEqual(['Who we are', 'What we hold and why', 'How long we keep it', 'Who processes it for us', 'Cookies', 'Your rights']);
    const text = PRIVACY_NOTICE_DRAFT.flatMap((section) => section.paragraphs).join(' ');
    for (const word of ['(contract)', 'legitimate interests', '12 months', '2 years', '30 days', 'Stripe', 'WorkOS', 'Anthropic', 'International Data Transfer Agreement', 'strictly necessary', 'one month', "Information Commissioner's Office", 'LRCLIB', 'Rooms guest data: 30 days', 'within 60 days', 'hashed IP address']) {
      expect(text).toContain(word);
    }
    expect(text).not.toContain('\u2014');
    // the provider is named, but its registered details stay placeholders until confirmed
    expect(text).toContain('run by REX Technologies [registered address, to be confirmed; company number, to be confirmed]');
    expect(text).toContain('REX Technologies is the controller');
  });

  it('says what is kept for music on a device, what Lucy’s provider is sent, and the free room record', () => {
    const text = PRIVACY_NOTICE_DRAFT.flatMap((section) => section.paragraphs).join(' ');
    // a device song's row holds more than a title, an artist and a fingerprint, and never the audio
    for (const word of ['album, genre, year, length and file format', 'tempo, beats, key, sections and loudness', 'a fingerprint of the file', 'never uploaded', 'File names, folders and the audio itself are not kept']) expect(text).toContain(word);
    // T-20261203-0cc0 and T-20261125-f8dd: the bar facts, the clip hash, and what the file hash is used for
    for (const word of ['harmony (chroma), tone colour (MFCC), drum pattern', 'its SHA-256 hash', 'a hash of the clip, never the clip itself', 'we use it only to recognise your songs', 'never to find out who else holds a recording']) expect(text).toContain(word);
    // T-20261129-8d8e: Lucy keeps device names, and the notice says so
    for (const word of ['the names you gave your devices', 'which of them are open', 'what is playing', 'the names and songs of your mixes', 'the songs waiting in a room you have open']) expect(text).toContain(word);
    // the room's social features, the survey and the free first room
    for (const word of ['loves for a song or a blend', 'votes in a round', 'dedication line chosen from a list', 'Survey answers', 'you may host one room free', 'a keyed hash of your verified email address', 'MusicBrainz', 'Cover Art Archive']) expect(text).toContain(word);
    // LRCLIB is sent the album too (src/selecta/lyrics/lrclib.py)
    expect(text).toContain('the artist, title, album and length of a song are sent to LRCLIB');
  });

  it('shows each point still to confirm as a marked note, never as raw brackets', () => {
    const points = openPoints();
    expect(points.length).toBeGreaterThan(0);
    for (const point of points) expect(point).toMatch(/^To confirm/);
    expect(points).toContain('To confirm: registered address; company number');
    expect(points).toContain('To confirm: privacy contact');
    const { container } = render(<PrivacyNoticeDraft />);
    expect(container.textContent).not.toMatch(/[[\]]/);
    expect(container.textContent).not.toContain('to be confirmed');
    expect([...container.querySelectorAll('mark')].map((mark) => mark.textContent)).toEqual(points);
    // and a notice with a point left open can never be on for everyone
    expect((cloud.flags as Record<string, { default?: boolean }>)[PRIVACY_DRAFT_FLAG].default).toBe(false);
  });
});
