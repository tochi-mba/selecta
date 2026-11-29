import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setLucyTransport } from '../lucy/client';
import type { LucyStatus } from '../lucy/types';
import { ProviderNote } from './LucyGate';

// In Cloud the Lucy level comes with the plan (ADR-0476 edge case 35), so the line that says which
// Lucy is answering offers no "Change": there is nothing there to change. Local mode keeps it,
// because a person on their own key really can change the AI service.

type Request = <T>(path: string, init?: RequestInit) => Promise<T>;

const status = (kind: 'builtin' | 'anthropic', label: string): LucyStatus => ({
  enabled: true,
  phases: { chat: true, proposals: true, commit: true, memory: false, voice: false },
  provider: { kind, label, model: null, base_url: null, remote: kind !== 'builtin', consented: true, key_set: true, mode: 'full', reason: null, capabilities: { streaming: true, tools: true, json_schema: true, context_tokens: null, cancellation: true } },
  budgets: { max_cycles: 0, max_steps: 0, max_seconds: 0, max_output_tokens: 0, spend_cap_usd: null },
  privacy: { share_lyrics: false, share_history: false, data_classes: [] },
} as unknown as LucyStatus);

afterEach(() => setLucyTransport(null));

describe('the line that says which Lucy is answering', () => {
  it('in Cloud names the plan’s level and opens Lucy’s settings, with nothing to change', () => {
    setLucyTransport({ request: (async () => ({})) as Request, base: '/lucy-cloud', pollMs: 500 });
    const open = vi.fn();
    render(<ProviderNote status={status('anthropic', 'Lucy Standard')} onSettings={open} />);
    expect(screen.getByText(/Using Lucy Standard\./)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Change' })).toBeNull();
    screen.getByRole('button', { name: 'Lucy’s settings' }).click();
    expect(open).toHaveBeenCalledTimes(1);
    // never a model or a provider's name (ADR-0484 rule 4)
    expect(document.body.textContent).not.toMatch(/Claude|Sonnet|Opus|Haiku|Anthropic/);
  });

  it('on the computer app still offers Change, where the AI service really is the person’s choice', () => {
    render(<ProviderNote status={status('anthropic', 'Anthropic')} onSettings={() => {}} />);
    expect(screen.getByRole('button', { name: 'Change' })).toBeInTheDocument();
  });
});
