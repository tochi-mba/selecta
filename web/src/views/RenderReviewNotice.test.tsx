import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LISTEN_THROUGH_NOTICE, RenderReviewNotice } from './RenderReviewNotice';

describe('RenderReviewNotice', () => {
  it('renders nothing when listen-through is not needed', () => {
    const { container } = render(
      <RenderReviewNotice review={{ needs_listen_through: false, affected_transitions: [] }} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it('shows the exact listening notice and wires preview + dismiss actions', () => {
    const onPreview = vi.fn();
    const onDismiss = vi.fn();
    render(
      <RenderReviewNotice
        review={{
          needs_listen_through: true,
          affected_transitions: ['10>20', '20>30'],
          notice: LISTEN_THROUGH_NOTICE,
        }}
        onPreviewAffected={onPreview}
        onDismiss={onDismiss}
      />,
    );
    expect(screen.getByText(LISTEN_THROUGH_NOTICE)).toBeTruthy();
    expect(screen.getByText(/2 transitions changed/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Preview affected transition' }));
    expect(onPreview).toHaveBeenCalledWith('10>20');
    fireEvent.click(screen.getByRole('button', { name: 'Mark as listened' }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });
});
