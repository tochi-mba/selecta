/**
 * Pure mood derivation and pat-trick repertoire for Lucy's expressive face,
 * shared with LUCY-ui and tochi-mba.github.io (agent-robot-avatar, MIT).
 *
 * Every face mood is derived purely from real conversation, stream, and step state
 * (ADR-0477 Rule 4): no component tells the face to loop decoratively.
 */
import type { StreamState } from '../stream';
import { isRunActive, type LucyView } from '../reducer';

export type Mood =
  | 'asleep'
  | 'idle'
  | 'attentive'
  | 'sent'
  | 'thinking'
  | 'working'
  | 'speaking'
  | 'needs_you'
  | 'blocked'
  | 'done'
  | 'failed'
  | 'disconnected';

export const MOODS: readonly Mood[] = [
  'asleep',
  'idle',
  'attentive',
  'sent',
  'thinking',
  'working',
  'speaking',
  'needs_you',
  'blocked',
  'done',
  'failed',
  'disconnected',
];

export const TRICKS = ['surprise', 'love', 'random', 'inspect', 'angry'] as const;
export type Trick = (typeof TRICKS)[number];

/** How long a finished turn outcome stays lit before settling back to idle. */
export const OUTCOME_MS = 4000;

/** Head ink in both Dark and Light themes, matching the asleep inline SVG drawing: the
 * `--lucy-face-ink` token, read when the face is drawn, so the colour lives in tokens.css only. */
export function faceColor(root: Element | null = typeof document === 'undefined' ? null : document.documentElement): string {
  const ink = root ? getComputedStyle(root).getPropertyValue('--lucy-face-ink').trim() : '';
  return ink || 'currentColor';
}

export type FaceOutcome = { kind: 'done' | 'failed' | 'blocked'; at: number };

export interface MoodInput {
  enabled: boolean;
  awake: boolean;
  stream: StreamState | 'idle';
  running: boolean;
  working: boolean;
  speaking: boolean;
  sent: boolean;
  needsYou: boolean;
  blocked: boolean;
  composing: boolean;
  outcome: FaceOutcome | null;
  now: number;
}

const LOST: ReadonlySet<string> = new Set(['reconnecting', 'refused', 'resync']);

export function moodFor(input: MoodInput): Mood {
  if (!input.enabled || !input.awake) return 'asleep';
  if (LOST.has(input.stream)) return 'disconnected';
  if (input.needsYou) return 'needs_you';
  if (input.blocked) return 'blocked';
  if (input.speaking) return 'speaking';
  if (input.sent) return 'sent';
  if (input.running) return input.working ? 'working' : 'thinking';
  if (input.outcome !== null && input.now - input.outcome.at < OUTCOME_MS) {
    return input.outcome.kind;
  }
  return input.composing ? 'attentive' : 'idle';
}

/** Derive Lucy's live mood directly from Selecta's LucyView reducer state. */
export function moodFromView(
  view: LucyView,
  options: {
    enabled?: boolean;
    awake?: boolean;
    stream?: StreamState | 'idle' | null;
    composing?: boolean;
    sending?: boolean;
    outcome?: FaceOutcome | null;
    now?: number;
  } = {},
): Mood {
  const running = isRunActive(view.run);
  const working =
    running &&
    (view.run?.state === 'running_tools' ||
      Object.values(view.cards).some((card) => card.status === 'running' || card.status === 'queued'));
  const speaking =
    running &&
    (view.run?.state === 'streaming' ||
      view.messages.some((message) => message.role === 'assistant' && message.status === 'streaming'));
  const hasCommit = Object.values(view.commits).some((c) => c.status === 'committed');
  const needsYou =
    view.run?.state === 'awaiting_permission' ||
    view.run?.state === 'awaiting_user' ||
    view.permissions.some((permission) => permission.status === 'pending') ||
    (!!view.proposal && !hasCommit && !running);
  const blocked = view.run?.state === 'interrupted' || view.run?.state === 'cancelled';
  const active = running || needsYou || Boolean(options.sending) || Boolean(options.composing);
  const awake = options.awake ?? active;
  return moodFor({
    enabled: options.enabled ?? true,
    awake,
    stream: options.stream ?? 'idle',
    running,
    working,
    speaking,
    sent: Boolean(options.sending) && !running,
    needsYou,
    blocked,
    composing: Boolean(options.composing),
    outcome: options.outcome ?? null,
    now: options.now ?? Date.now(),
  });
}

export function trickAt(count: number): Trick {
  return TRICKS[((count % TRICKS.length) + TRICKS.length) % TRICKS.length]!;
}

export function trickAnnouncement(trick: Trick | null): string {
  if (trick === null) return 'Lucy woke up.';
  const lines: Record<Trick, string> = {
    surprise: 'Lucy perks up at that track.',
    love: 'Lucy loves that blend.',
    random: 'Lucy spins the crate.',
    inspect: 'Lucy takes a closer look.',
    angry: 'Lucy grumbles at a rough tempo jump.',
  };
  return lines[trick];
}

export const MOOD_TEXT: Record<Mood, string> = {
  asleep: 'Lucy is resting. Press to wake her.',
  idle: 'Lucy is ready.',
  attentive: 'Lucy is watching you type.',
  sent: 'Lucy has your message.',
  thinking: 'Lucy is thinking.',
  working: 'Lucy is working through her steps.',
  speaking: 'Lucy is answering.',
  needs_you: 'Lucy has something ready for your decision.',
  blocked: 'Lucy paused here.',
  done: 'Lucy finished.',
  failed: 'Lucy could not finish that.',
  disconnected: 'Lucy lost the connection and is trying again.',
};
