import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { BLEND_FROM, BLEND_TO } from '../BlendArt';
import { Welcome } from '../Welcome';
import { blendShare, drawingShare, stageWords } from './DotMatrixStage';
import { LANDING_FLAGS, setLandingFlags, type LandingFlag } from './landingFlags';

const ALL = Object.fromEntries(LANDING_FLAGS.map((id) => [id, true])) as Record<LandingFlag, boolean>;

describe('the dots behind the hero', () => {
  afterEach(() => setLandingFlags(null));

  it('cross over with the drawing’s blend and with the measured blend window, nowhere else', () => {
    expect(drawingShare(0)).toBe(0);
    expect(drawingShare(BLEND_FROM)).toBe(0);
    expect(drawingShare((BLEND_FROM + BLEND_TO) / 2)).toBeCloseTo(0.5, 6);
    expect(drawingShare(1)).toBe(1);
    expect(blendShare({ elapsed: 5, mark: 10, window: 8 })).toBe(0);
    expect(blendShare({ elapsed: 14, mark: 10, window: 8 })).toBe(0.5);
    expect(blendShare({ elapsed: 30, mark: 10, window: 8 })).toBe(1);
    expect(blendShare({ elapsed: 10, mark: 10, window: 0 })).toBe(1);
  });

  it('say Preview whenever they follow the drawing, and Live only for the visitor’s own blend', () => {
    expect(stageWords({ playing: false, still: false, tryOn: true })).toMatch(/^Preview: /);
    expect(stageWords({ playing: false, still: false, tryOn: false })).toMatch(/^Preview: /);
    expect(stageWords({ playing: false, still: true, tryOn: true })).toMatch(/^Preview: a still drawing/);
    expect(stageWords({ playing: true, still: false, tryOn: true })).toMatch(/^Live: .*blend point SelectaDJ measured/);
    // with no way to play a blend on the page, it never points to one
    expect(stageWords({ playing: false, still: false, tryOn: false })).not.toMatch(/below/);
  });

  it('frame the hero as decoration, with the meaning in words, and go entirely with the flag off', () => {
    setLandingFlags(ALL);
    const { container, unmount } = render(<Welcome problem={null} onSignIn={() => undefined} onSignUp={() => undefined} />);
    const hero = container.querySelector('.welcome-hero')!;
    expect(hero).toHaveAttribute('data-stage');
    expect(hero.querySelector('.dot-matrix')).toHaveAttribute('aria-hidden', 'true');
    expect(screen.getByText(/^Preview: /)).toBeInTheDocument();
    unmount();
    setLandingFlags({ ...ALL, 'cloud.welcome_stage': false });
    const off = render(<Welcome problem={null} onSignIn={() => undefined} onSignUp={() => undefined} />);
    const plain = off.container.querySelector('.welcome-hero')!;
    expect(plain).not.toHaveAttribute('data-stage');
    expect(plain.querySelector('.dot-matrix, .welcome-stage-note')).toBeNull();
    expect(Array.from(plain.children, (child) => child.className)).toEqual(['welcome-words', 'welcome-art']);
  });
});
