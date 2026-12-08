import { errorText } from '../errors';
import type { Request } from '../api';
import { FormEvent, useEffect, useId, useState } from 'react';
import { useFlag } from '../flags';
import { Action } from '../ui/controls';
import { Skeleton } from '../ui/Skeleton';
import { Notice, SettingsCard } from './AccountLayout';
import { readTaste, saveLearning, tasteConnected, useTaste } from './taste';
import './taste.css';

// Two Settings cards over the member's taste (src/selecta/taste/routes.py):
//
// - "Learn from what I play and skip" (`learning.listening_events`), under Data & privacy. The
//   switch shows only what the server last said, so it never claims a choice that was not saved;
//   off, the server keeps none of it and mixes stop using what it kept.
// - "What Lucy remembers" (`learning.lucy_memory`), under Lucy: the house rules Lucy keeps for
//   this workspace, newest first. Add one in your own words; Forget removes it for good.

export function ListeningSwitch() {
  const shown = useFlag('learning.listening_events');
  // the account's taste store holds the switch; the signed-in app may connect it just after this
  // card mounts, and its own first read then fills the card
  const taste = useTaste();
  const learning = taste.ready ? taste.learning : null;
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState('');
  const [optimistic, setOptimistic] = useState<boolean | null>(null);

  useEffect(() => {
    if (!shown) return undefined;
    let live = true;
    readTaste(true).then((found) => {
      if (live && !found && tasteConnected()) setProblem('Your choice could not be read just now. Try again in a moment.');
    });
    return () => { live = false; };
  }, [shown]);

  if (!shown) return null;

  const shownLearning = optimistic ?? learning;

  const change = async (next: boolean) => {
    if (saving) return;
    setOptimistic(next);
    setSaving(true);
    setProblem('');
    try {
      await saveLearning(next);
    } catch {
      setProblem('Your choice was not saved. Nothing has changed. Try again in a moment.');
    } finally {
      setOptimistic(null);
      setSaving(false);
    }
  };

  return (
    <SettingsCard id="cloud-taste-listening" title="Listening" about="SelectaDJ can notice which songs you hear to the end and which you skip in the first 30 seconds, and lean your mixes that way." busy={saving}>
      {shownLearning === null && !problem
        ? <Skeleton lines={1} label="Reading your choice" />
        : shownLearning !== null && (
          <label className="choice">
            <input type="checkbox" role="switch" checked={shownLearning} disabled={saving} aria-busy={saving || undefined} onChange={(event) => void change(event.target.checked)} aria-describedby="cloud-taste-listening-what" />
            Learn from what I play and skip
          </label>
        )}
      <p className="acct-card-about" id="cloud-taste-listening-what">
        {shownLearning === false
          ? 'Off: nothing you play is saved, and your mixes no longer use what was saved before.'
          : 'Only the song, whether you finished or skipped it, and how long it played are saved, for 90 days. Songs you skip are rested, never banned.'}
      </p>
      {problem && <Notice tone="danger" role="alert">{problem}</Notice>}
    </SettingsCard>
  );
}

type Rule = { id: string; kind: string; words: string; created_at: number };

export function LucyRemembers({ request }: { request: Request }) {
  const shown = useFlag('learning.lucy_memory');
  const field = useId();
  const [rules, setRules] = useState<Rule[] | null>(null);
  const [most, setMost] = useState(50);
  const [words, setWords] = useState('');
  const [problem, setProblem] = useState('');
  const [said, setSaid] = useState('');

  useEffect(() => {
    if (!shown) return undefined;
    let live = true;
    request<{ rules: Rule[]; most?: number }>('/taste/memory').then(
      (found) => { if (live) { setRules(found.rules ?? []); if (found.most) setMost(found.most); } },
      () => { if (live) setProblem('What Lucy remembers could not be read just now. Try again in a moment.'); },
    );
    return () => { live = false; };
  }, [request, shown]);

  if (!shown) return null;

  const add = async () => {
    const text = words.trim();
    if (!text) return;
    setProblem('');
    try {
      const made = await request<Rule>('/taste/memory', { method: 'POST', body: JSON.stringify({ value: text }) });
      setRules((now) => [made, ...(now ?? [])]);
      setWords('');
      setSaid('Lucy will remember that.');
    } catch (error) {
      setProblem(errorText(error) || 'That was not saved. Try again in a moment.');
    }
  };
  const forget = async (rule: Rule) => {
    setProblem('');
    const previous = rules;
    // Optimistically remove immediately; roll back on error.
    setRules((now) => (now ?? []).filter((kept) => kept.id !== rule.id));
    setSaid('Forgotten.');
    try {
      await request(`/taste/memory/${encodeURIComponent(rule.id)}`, { method: 'DELETE' });
    } catch {
      setRules(previous);
      setSaid('');
      setProblem('That was not forgotten. Try again in a moment.');
    }
  };
  const full = (rules?.length ?? 0) >= most;

  return (
    <SettingsCard id="cloud-lucy-remembers" title="What Lucy remembers" about="House rules Lucy keeps for this workspace, such as “No explicit songs before 9pm”. Forget one and it is gone.">
      {rules === null && !problem
        ? <Skeleton lines={2} label="Reading what Lucy remembers" />
        : rules !== null && (rules.length === 0
          ? <p className="acct-card-about">Nothing yet. Add a house rule below.</p>
          : (
            <ul className="taste-rules" aria-label="What Lucy remembers">
              {rules.map((rule) => (
                <li key={rule.id}>
                  <span dir="auto">{rule.words}</span>
                  <Action type="button" className="quiet" run={() => forget(rule)} working="Forgetting…" aria-label={`Forget: ${rule.words}`}>Forget</Action>
                </li>
              ))}
            </ul>
          ))}
      {rules !== null && (
        <form className="taste-rule-form" onSubmit={(event: FormEvent) => { event.preventDefault(); void add(); }}>
          <label className="visually-hidden" htmlFor={field}>A house rule for Lucy</label>
          <input id={field} value={words} maxLength={300} placeholder="A house rule, in your own words" autoComplete="off" disabled={full} onChange={(event) => setWords(event.target.value)} />
          <Action type="button" run={add} working="Saving…" disabled={full || !words.trim()}>Remember this</Action>
        </form>
      )}
      {full && <p className="acct-card-about">Lucy keeps up to {most} house rules. Forget one to add another.</p>}
      <p className="visually-hidden" role="status">{said}</p>
      {problem && <Notice tone="danger" role="alert">{problem}</Notice>}
    </SettingsCard>
  );
}
