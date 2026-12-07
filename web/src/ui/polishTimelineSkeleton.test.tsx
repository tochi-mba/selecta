import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Skeleton } from './Skeleton';

/** UI/UX polish ADR-0036 P0035: Edit's placeholders keep the timeline's and the inspector's geometry.
 * The timeline is song rows with a transition hanging between each pair, so the placeholder is too,
 * at the same row heights the long timeline reserves; the inspector placeholder keeps its panel. */

describe('P0035 Edit placeholders', () => {
  it('the timeline placeholder alternates song rows and transitions, one fewer transition than songs', () => {
    const { container } = render(<Skeleton variant="timeline" lines={4} label="Opening your draft" />);
    expect(screen.getByRole('status', { name: 'Opening your draft' })).toHaveAttribute('aria-busy', 'true');
    const units = [...container.querySelectorAll('.skeleton-content > .skeleton-unit')];
    expect(units.map((unit) => (unit.classList.contains('skeleton-song') ? 'song' : 'seam'))).toEqual(
      ['song', 'seam', 'song', 'seam', 'song', 'seam', 'song'],
    );
    // a song row has a grip column, its title and artist and its facts; a transition its name, region and action
    expect(units[0].querySelectorAll('.skeleton-grip, .skeleton-title, .skeleton-detail, .skeleton-meta')).toHaveLength(4);
    expect(units[1].querySelectorAll('.skeleton-title, .skeleton-region, .skeleton-action')).toHaveLength(3);
    // shapes only: nothing a screen reader or a person could read as a song
    expect(container.querySelector('.skeleton-content')).toHaveAttribute('aria-hidden', 'true');
    expect(container.querySelector('.skeleton-content')!.textContent).toBe('');
  });

  it('one song still draws a row and no transition', () => {
    const { container } = render(<Skeleton variant="timeline" lines={1} />);
    expect(container.querySelectorAll('.skeleton-song')).toHaveLength(1);
    expect(container.querySelectorAll('.skeleton-seam')).toHaveLength(0);
  });

  it('the inspector placeholder keeps its panel', () => {
    const { container } = render(<Skeleton variant="inspector" lines={5} />);
    expect(container.querySelectorAll('.skeleton-unit')).toHaveLength(1);
    expect(container.querySelectorAll('.skeleton-region, .skeleton-action')).toHaveLength(2);
  });
});
