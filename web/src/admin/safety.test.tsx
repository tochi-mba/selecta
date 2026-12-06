// ActionButton's half-second guard (doc 07b 7B.7): a press right after the button is switched on
// does nothing, and says so beside the button until the button is armed.
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AdminFetch, Me } from './adminApi';
import { ActionButton, ConsoleContext } from './safety';

let clock = 1_000_000;
beforeEach(() => { vi.useFakeTimers(); vi.spyOn(Date, 'now').mockImplementation(() => clock); });
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

const ctx = {
  api: (async () => ({})) as unknown as AdminFetch, me: { user_id: 'me', roles: [], permissions: [], session: { id: 's', expires_at: 0 } } as unknown as Me,
  can: () => true, changesUntil: 4_000_000_000, makeChanges: async () => undefined, stopChanges: async () => undefined,
  needs: () => 'Needs the Billing role', spec: () => undefined, toast: () => undefined, ask: () => undefined,
};

describe('ActionButton', () => {
  it('says an early press was ignored, then takes the next press once armed', () => {
    const onPress = vi.fn();
    render(<ConsoleContext.Provider value={ctx}><ActionButton permission="x" onPress={onPress}>Cancel</ActionButton></ConsoleContext.Provider>);
    clock += 100;
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onPress).not.toHaveBeenCalled();
    expect(screen.getByRole('status')).toHaveTextContent('Just switched on: press again in a moment');
    clock += 400;
    act(() => { vi.advanceTimersByTime(400); });
    expect(screen.queryByRole('status')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onPress).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('status')).toBeNull();
  });
});
