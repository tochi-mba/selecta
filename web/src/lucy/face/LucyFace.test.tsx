import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LucyFace } from './LucyFace';

describe('LucyFace', () => {
  it('renders static asleep SVG without loading agent-robot-avatar while asleep', () => {
    const load = vi.fn().mockResolvedValue(undefined);
    const { container } = render(<LucyFace mood="asleep" size="pill" load={load} />);
    expect(container.querySelector('svg.lucy-face-svg')).toBeInTheDocument();
    expect(container.querySelector('agent-robot-avatar')).toBeNull();
    expect(load).not.toHaveBeenCalled();
  });

  it('wakes lazily on pat and cycles tricks cleanly', async () => {
    const load = vi.fn().mockResolvedValue(undefined);
    const { container } = render(<LucyFace mood="asleep" size="peek" interactive load={load} />);
    const button = screen.getByRole('button');
    fireEvent.click(button);
    await waitFor(() => expect(load).toHaveBeenCalledOnce());
    await waitFor(() => expect(container.querySelector('agent-robot-avatar')).toBeInTheDocument());
    fireEvent.click(button);
    expect(screen.getByRole('status')).toHaveTextContent('Lucy perks up at that track.');
  });
});
