import { useEffect, useId, useState } from 'react';
import { useFlag } from '../flags';
import { Action } from '../ui/controls';
import { useVisiblePoll } from '../ui/useVisiblePoll';
import { vibeLine, type VibePulse } from './vibeWords';

// Room presets (`rooms.presets`) and the room's vibe for the host (`rooms.vibe_pulse`).
//
// - PresetPicker: "Start from" on the open-a-room form: the three ready-made presets, then the
//   host's own (GET /api/room-presets). Choosing one sets the room's settings when it opens.
// - SavePreset: "Save as preset": the settings in hand, kept under a name (POST, the same name
//   replaces it). A host keeps up to 20.
// - RoomVibe: which way guests lean over the last ten minutes (Lift energy, Keep pace, Chill
//   down), as counts that name nobody, read from the room's pulse.

type Api = <T>(path: string, init?: RequestInit, workspaceId?: string) => Promise<T>;
export type RoomPreset = { id: string; name: string; builtin: boolean; settings: Record<string, unknown> };

export function PresetPicker({ api, workspaceId, chosen, choose }: {
  api: Api; workspaceId: string;
  chosen: string;
  /** a preset was chosen (null: none, the usual settings) */
  choose: (preset: RoomPreset | null) => void;
}) {
  const on = useFlag('rooms.presets');
  const field = useId();
  const [presets, setPresets] = useState<RoomPreset[]>([]);
  useEffect(() => {
    if (!on) return undefined;
    let live = true;
    api<{ presets: RoomPreset[] }>('/room-presets', {}, workspaceId).then((answer) => { if (live) setPresets(answer.presets ?? []); }, () => undefined);
    return () => { live = false; };
  }, [api, workspaceId, on]);
  if (!on || !presets.length) return null;
  const builtin = presets.filter((preset) => preset.builtin);
  const own = presets.filter((preset) => !preset.builtin);
  return (
    <div className="room-preset">
      <label htmlFor={field}>Start from</label>
      <select id={field} value={chosen} onChange={(event) => choose(presets.find((preset) => preset.id === event.target.value) ?? null)}>
        <option value="">Your usual settings</option>
        <optgroup label="Ready-made">{builtin.map((preset) => <option key={preset.id} value={preset.id}>{preset.name}</option>)}</optgroup>
        {own.length > 0 && <optgroup label="Yours">{own.map((preset) => <option key={preset.id} value={preset.id}>{preset.name}</option>)}</optgroup>}
      </select>
    </div>
  );
}

export function SavePreset({ api, workspaceId, settings, tell }: {
  api: Api; workspaceId: string;
  /** the settings to keep */
  settings: Record<string, unknown>;
  tell: (words: string, problem?: boolean) => void;
}) {
  const on = useFlag('rooms.presets');
  const field = useId();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  if (!on) return null;
  const save = async () => {
    const named = name.trim();
    if (!named) return;
    try {
      const saved = await api<RoomPreset>('/room-presets', { method: 'POST', body: JSON.stringify({ name: named, settings }) }, workspaceId);
      tell(`Saved as “${saved.name}”. Choose it next time you open a room.`);
      setOpen(false);
      setName('');
    } catch (problem) {
      tell((problem as Error).message || 'That preset was not saved. Try again.', true);
    }
  };
  if (!open) return <button type="button" className="quiet room-preset-save" onClick={() => setOpen(true)}>Save as preset</button>;
  return (
    <div className="room-preset room-preset-name">
      <label htmlFor={field}>Preset name</label>
      <div className="room-open-row">
        <input id={field} value={name} maxLength={48} autoComplete="off" placeholder="Friday night" onChange={(event) => setName(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); void save(); } }} />
        <Action type="button" run={save} working="Saving…" disabled={!name.trim()}>Save</Action>
        <button type="button" className="quiet" onClick={() => { setOpen(false); setName(''); }}>Cancel</button>
      </div>
    </div>
  );
}

/** What a preset keeps of a room's settings: the host's own choices, never the plan's limits copied
 * in when the room opened (the next room takes its plan's) nor the room's crate of songs. */
const NOT_KEPT = new Set(['max_guests', 'max_hours', 'renders_per_hour', 'crate_song_ids']);
export function presetSettings(settings: object): Record<string, unknown> {
  return Object.fromEntries(Object.entries(settings).filter(([key]) => !NOT_KEPT.has(key)));
}

export function RoomVibe({ api, workspaceId, base, live }: { api: Api; workspaceId: string; base: string; live: boolean }) {
  const on = useFlag('rooms.vibe_pulse');
  const [vibe, setVibe] = useState<VibePulse | null>(null);
  const look = async () => {
    const pulse = await api<{ vibe_pulse?: VibePulse }>(`${base}/pulse`, {}, workspaceId).catch(() => null); // no pulse: the vibe line is hidden
    setVibe(pulse?.vibe_pulse ?? null);
  };
  // read at once, then as often as the room's other counts
  useEffect(() => { if (on && live) void look(); }, [on, live, base]);
  useVisiblePoll(look, 5000, on && live);
  const line = on ? vibeLine(vibe) : null;
  if (!line) return null;
  return <span className="room-vibe" data-testid="room-vibe" data-direction={vibe?.direction ?? undefined}>Room vibe: {line}</span>;
}
