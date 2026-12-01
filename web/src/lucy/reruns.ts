import { useSyncExternalStore } from 'react';
import { lucy } from './client';
import type { Card, CardFilter, RerunAnswer } from './types';

/** A step card's filter edit, run again with no model (flag `lucy.reruns`,
 * `POST /api/lucy-cloud/plans/{plan}/rerun`). The answer holds the new card of every step that ran;
 * each is kept here by plan and step, so every card of the plan shows its new result at once. The
 * conversation's own record is not changed: reopened later, the cards show what Lucy did. */

const changed = new Map<string, Partial<Card>>();
const listeners = new Set<() => void>();
let version = 0;

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function rerunOf(plan: string, step: string): Partial<Card> | undefined {
  return changed.get(`${plan}/${step}`);
}

/** The card with its rerun's result over it, when it has one. */
export function useRerunCard(card: Card): Card {
  useSyncExternalStore(subscribe, () => version, () => version);
  const over = rerunOf(card.plan, card.step);
  return over ? { ...card, ...over, plan: card.plan, step: card.step, run: card.run, turn: card.turn } : card;
}

export async function rerunCard(card: Card, filters: CardFilter[]): Promise<RerunAnswer> {
  const answer = await lucy.rerun(card.plan, card.step, filters);
  for (const [step, next] of Object.entries(answer.cards ?? {})) changed.set(`${answer.plan}/${step}`, next);
  version += 1;
  for (const listener of listeners) listener();
  return answer;
}

/** The filters a card can change: a search's words or a filter's rules (`visual.filters`). */
export function editableFilters(card: Card): CardFilter[] {
  if (card.op !== 'tracks.search' && !card.op.endsWith('.filter')) return [];
  const visual = card.visual && typeof card.visual === 'object' ? card.visual as Record<string, unknown> : {};
  const filters = Array.isArray(visual.filters) ? visual.filters : [];
  return filters.flatMap((one) => {
    if (!one || typeof one !== 'object') return [];
    const rec = one as Record<string, unknown>;
    return typeof rec.field === 'string' ? [{ field: rec.field, op: typeof rec.op === 'string' ? rec.op : 'eq', value: rec.value }] : [];
  });
}

/** For tests: forget every rerun. */
export function forgetReruns(): void {
  changed.clear();
  version += 1;
}
