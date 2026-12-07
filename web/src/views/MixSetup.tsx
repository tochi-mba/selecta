import { errorText } from '../errors';
import { type PointerEvent, useEffect, useRef, useState } from 'react';
import { ApiError, SongRow, Status } from '../api';
import { useApi } from '../requestContext';
import { flagOn, useFlags } from '../flags';
import { ScopeTag } from './MixIntent';
import { Action, Dialog, Problem } from '../ui/controls';
import { EnergyHorizon, FeelDiagram, HORIZON_STOPS, measuredHorizon } from '../ui/MusicObjects';
import { SET_LENGTHS } from '../lib';
import { ViewProps } from './shared';
import { useArcTrail } from './arcTrail';

const ARC_STOPS = HORIZON_STOPS;
const DEFAULT_ARC = [62, 72, 100, 85, 68];
const ARC_PRESETS = [
  { label: 'Build to a peak', values: [35, 50, 65, 85, 100] },
  { label: 'Peak then settle', values: [45, 75, 100, 70, 40] },
  { label: 'Even energy', values: [72, 75, 75, 75, 72] },
] as const;

const FEEL_WORDS: Record<string, string> = { balanced: 'Each mix chooses its feel', seamless: 'Smooth blends', punchy: 'Punchy changes' };
// S31-0081-05: this line shows on the featured pick, so it says what happens rather than the DJ term "stem"
const STEM_WORDS: Record<string, string> = { never: 'no part-by-part moves', sometimes: 'part-by-part moves sometimes', often: 'part-by-part moves often' };

/** How the next mix will get built, in one line, so it can be seen without opening anything. */
export function buildSummary(steering: Status['steering']): string {
  // only what this build lets someone shape
  const parts = [
    flagOn('mixes.shaping.feel') && (FEEL_WORDS[steering.mix_language] ?? steering.mix_language),
    flagOn('mixes.shaping.stem_moves') && (STEM_WORDS[steering.stems] ?? steering.stems),
    flagOn('mixes.shaping.energy_arc') && (steering.energy_arc ? 'your energy shape' : 'each mix’s own energy'),
    flagOn('mixes.shaping.destination') && (steering.target ? `ending on ${steering.target_label ?? 'your chosen song'}` : 'SelectaDJ chooses the ending'),
  ];
  return parts.filter(Boolean).join(' · ');
}

/** How the next mix gets built. It stays out of the way until someone wants it. */
export function MixSetup({ status, mix, refreshStatus, notify, onClose, songs, onSongs }: Pick<ViewProps, 'status' | 'mix' | 'refreshStatus' | 'notify'> & {
  onClose: () => void;
  /** MP-0283-06: the length chosen on Make a Mix, so energy, duration and song count are shaped in one place */
  songs?: number;
  onSongs?: (songs: number) => void;
}) {
  const { get, post } = useApi();
  const [problem, setProblem] = useState('');
  const [mixLanguage, setMixLanguage] = useState(status.steering.mix_language);
  const [stemFrequency, setStemFrequency] = useState(status.steering.stems);
  const [energyArc, setEnergyArc] = useState<number[] | null>(status.steering.energy_arc);
  const [arcSaving, setArcSaving] = useState(false);
  const [arcAttempt, setArcAttempt] = useState(0);
  const [destinationQuery, setDestinationQuery] = useState('');
  const [destinationResults, setDestinationResults] = useState<SongRow[]>([]);
  const [activeDestination, setActiveDestination] = useState(-1);
  const [destinationLoading, setDestinationLoading] = useState(false);
  const [destinationFailed, setDestinationFailed] = useState(false);
  const [destinationAttempt, setDestinationAttempt] = useState(0);
  const [destination, setDestination] = useState<{ id: string; label: string } | null>(
    status.steering.target
      ? { id: status.steering.target, label: status.steering.target_label ?? `Song ${status.steering.target}` }
      : null,
  );
  // only the last thing moved gets saved, and an answer to an older save can't move it back
  const arcSaves = useRef(0);
  const drawing = useRef<{ id: number; previous: number[] | null } | null>(null);
  // SF-0243-02/03: a stroke in progress is a sketch. Nothing is saved until the finger or mouse lets
  // go, and Escape, a cancelled pointer or leaving the page puts the shape back as it was.
  const [drawingNow, setDrawingNow] = useState(false);
  const arcWrites = useRef(0);
  const savedArc = useRef(JSON.stringify(status.steering.energy_arc));
  const steerQueue = useRef<Promise<void>>(Promise.resolve());
  const languageVersion = useRef(0);
  const languageConfirmed = useRef(status.steering.mix_language);
  const stemsVersion = useRef(0);
  const stemsConfirmed = useRef(status.steering.stems);
  const destinationVersion = useRef(0);
  const destinationConfirmed = useRef(destination);

  const changedElsewhere = (error: unknown) => error instanceof ApiError && error.code === 'setting_changed';
  const newerSteering = async () => {
    const fresh = await get<Status>('/status').catch(() => null); // no fresh status: the steering last shown is used
    refreshStatus();
    return fresh?.steering ?? status.steering;
  };
  // The server accepts one steering write at a time. Sending them in order means an
  // older slow reply cannot overwrite the last choice, including when the user revises
  // the same setting before the first request finishes.
  // T0096: `seen` is read when the write is actually sent, so it is what the page last saw saved,
  // and a newer choice made in another window is reported instead of being silently replaced.
  const enqueueSteer = (action: string, value: string | number[] | null, seen?: () => unknown): Promise<void> => {
    const work = steerQueue.current.then(async () => {
      await post('/steer', seen ? { action, value, expected: seen() } : { action, value });
    });
    steerQueue.current = work.catch(() => { /* the queue only orders writes; the caller gets work and its failure */ });
    return work;
  };
  useEffect(() => {
    if (drawingNow) return;
    const snapshot = JSON.stringify(energyArc);
    const mine = ++arcSaves.current;
    // Reverting to the previously saved value still needs a write if another,
    // now-obsolete write is already in flight.
    if (snapshot === savedArc.current && arcWrites.current === 0) {
      setArcSaving(false);
      return;
    }
    setArcSaving(true);
    const timer = window.setTimeout(() => {
      arcWrites.current += 1;
      void enqueueSteer('energy_arc', energyArc, () => (savedArc.current ? JSON.parse(savedArc.current) : null))
        .then(() => {
          savedArc.current = snapshot;
          if (mine !== arcSaves.current) return;
          setArcSaving(false);
          setProblem('');
          refreshStatus();
        })
        .catch((error: Error) => {
          if (mine !== arcSaves.current) return;
          setArcSaving(false);
          setProblem(error.message);
          if (changedElsewhere(error)) void newerSteering().then((steering) => {
            savedArc.current = JSON.stringify(steering.energy_arc);
            setEnergyArc(steering.energy_arc);
          });
        })
        .finally(() => { arcWrites.current -= 1; });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [energyArc, refreshStatus, arcAttempt, drawingNow]);

  useEffect(() => {
    if (!drawingNow) return;
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape' || !drawing.current) return;
      event.preventDefault();
      event.stopPropagation();
      setEnergyArc(drawing.current.previous);
      drawing.current = null;
      setDrawingNow(false);
    };
    window.addEventListener('keydown', escape, true);
    return () => window.removeEventListener('keydown', escape, true);
  }, [drawingNow]);

  useEffect(() => {
    const query = destinationQuery.trim();
    if (query.length < 2) {
      setDestinationResults([]);
      setDestinationLoading(false);
      setDestinationFailed(false);
      return;
    }
    let live = true;
    setDestinationLoading(true);
    setActiveDestination(-1);
    setDestinationFailed(false);
    setDestinationResults([]);
    const timer = window.setTimeout(() => {
      get<SongRow[]>(`/songs?q=${encodeURIComponent(query)}&state=ready&limit=20`)
        .then((rows) => {
          if (live) setDestinationResults(rows.filter((row) => !row.never && (!flagOn('lyrics.lookup') || ['synced', 'instrumental'].includes(row.lyric_status ?? ''))));
        })
        .catch(() => { if (live) setDestinationFailed(true); }).finally(() => { if (live) setDestinationLoading(false); });
    }, 120);
    return () => { live = false; window.clearTimeout(timer); };
  }, [destinationQuery, destinationAttempt]);

  const chooseMixLanguage = async (value: string) => {
    const mine = ++languageVersion.current;
    setMixLanguage(value);
    try {
      await enqueueSteer('mix_language', value, () => languageConfirmed.current);
      languageConfirmed.current = value;
      if (mine === languageVersion.current) {
        setProblem('');
        refreshStatus();
      }
    } catch (error) {
      if (mine === languageVersion.current) {
        setMixLanguage(languageConfirmed.current);
        setProblem(errorText(error));
        if (changedElsewhere(error)) {
          const steering = await newerSteering();
          languageConfirmed.current = steering.mix_language;
          if (mine === languageVersion.current) setMixLanguage(steering.mix_language);
        }
      }
    }
  };
  const chooseStemFrequency = async (value: string) => {
    const mine = ++stemsVersion.current;
    setStemFrequency(value);
    try {
      await enqueueSteer('stems', value, () => stemsConfirmed.current);
      stemsConfirmed.current = value;
      if (mine === stemsVersion.current) {
        setProblem('');
        refreshStatus();
      }
    } catch (error) {
      if (mine === stemsVersion.current) {
        setStemFrequency(stemsConfirmed.current);
        setProblem(errorText(error));
        if (changedElsewhere(error)) {
          const steering = await newerSteering();
          stemsConfirmed.current = steering.stems;
          if (mine === stemsVersion.current) setStemFrequency(steering.stems);
        }
      }
    }
  };
  const chooseDestination = async (song: SongRow | null) => {
    const mine = ++destinationVersion.current;
    const next = song ? { id: String(song.id), label: `${song.title ?? 'Untitled'} - ${song.artist ?? 'Unknown artist'}` } : null;
    setDestination(next);
    try {
      await enqueueSteer('take_me_to', next?.id ?? '', () => destinationConfirmed.current?.id ?? null);
      destinationConfirmed.current = next;
      if (mine === destinationVersion.current) {
        setProblem('');
        setDestinationQuery('');
        setDestinationResults([]);
        refreshStatus();
        notify(next ? `Future mixes will try to land on ${next.label}.` : 'SelectaDJ will choose the ending again.');
      }
    } catch (error) {
      if (mine === destinationVersion.current) {
        setDestination(destinationConfirmed.current);
        setProblem(errorText(error));
        if (changedElsewhere(error)) {
          const steering = await newerSteering();
          const newer = steering.target
            ? { id: steering.target, label: steering.target_label ?? `Song ${steering.target}` }
            : null;
          destinationConfirmed.current = newer;
          if (mine === destinationVersion.current) setDestination(newer);
        }
      }
    }
  };

  const arcSaved = JSON.stringify(energyArc) === savedArc.current;
  const arcPreview = energyArc ?? DEFAULT_ARC;
  const achieved = measuredHorizon(mix);
  const updateStop = (index: number, value: number) => {
    const next = [...arcPreview];
    next[index] = Math.round(Math.min(100, Math.max(0, Number.isFinite(value) ? value : 0)));
    setEnergyArc(next);
  };
  const drawArcAt = (event: PointerEvent<SVGSVGElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    const x = ((event.clientX - bounds.left) / (bounds.width || 1)) * 100;
    const y = ((event.clientY - bounds.top) / (bounds.height || 1)) * 40;
    const stop = Math.round(Math.max(0, Math.min(100, x)) / 25);
    const energy = Math.round(Math.max(0, Math.min(100, (38 - y) / 0.34)));
    updateStop(stop, energy);
  };

  const arcTrail = useArcTrail(arcPreview);
  // Escape takes a drawing back without a pointer event, so the trail goes with it
  const abandonTrail = arcTrail.abandon;
  useEffect(() => { if (!drawingNow) abandonTrail(); }, [drawingNow, abandonTrail]);

  const on = useFlags();
  const feel = on('mixes.shaping.feel');
  const stems = on('mixes.shaping.stem_moves');
  const arc = on('mixes.shaping.energy_arc');
  const goal = on('mixes.shaping.destination');
  return (
    <Dialog title="Shape the next mix" onClose={onClose} footer={<button className="primary" onClick={onClose}>Done shaping</button>}>
      <p className="eyebrow">Optional shape{on('mixes.intent_language') && <> <ScopeTag scope="saved-default" /></>}</p>
      <p className="hint">These stay as your defaults for every new mix you build. They don’t change a mix you’ve already got or anything playing now. You can change any transition song by song later.</p>
      {problem && <p className="warn" role="alert">{problem}</p>}

      {(feel || stems) && <h3 className="setup-group">How transitions feel</h3>}
      {feel && (
      <section className="mix-steering" aria-label="Mix controls">
        <label htmlFor="mix-language">Transition feel</label>
        <select id="mix-language" value={mixLanguage} onChange={(event) => void chooseMixLanguage(event.target.value)}>
          <option value="balanced">Let each mix choose</option>
          <option value="seamless">Smooth blends</option>
          <option value="punchy">Punchy changes</option>
        </select>
        <FeelDiagram feel={mixLanguage} />
      </section>
      )}

      {stems && (
      <section className="mix-steering" aria-label="Stem transition controls">
        <label htmlFor="stem-frequency">Stem-assisted moves</label>
        <select id="stem-frequency" value={stemFrequency} onChange={(event) => void chooseStemFrequency(event.target.value)}>
          <option value="never">Never</option>
          <option value="sometimes">Sometimes</option>
          <option value="often">Often</option>
        </select>
        <p className="hint">{on('lyrics.word_timing') ? 'Vocal rides and word hand-offs.' : 'Vocal rides and stem blends.'} They’re only used where the pair fits and the render passes its checks.</p>
      </section>
      )}

      {(arc || goal || (songs !== undefined && onSongs)) && <h3 className="setup-group">Where the mix goes</h3>}
      {songs !== undefined && onSongs && (
      <section className="mix-length" aria-labelledby="mix-length-title">
        <span className="energy-arc-title" id="mix-length-title">How long</span>
        <div className="chips" role="group" aria-label="How long, roughly">
          {SET_LENGTHS.map((option) => (
            <button key={option.songs} type="button" aria-pressed={songs === option.songs} onClick={() => onSongs(option.songs)}>
              About {option.label} <span className="soft">· {option.songs} songs</span>
            </button>
          ))}
        </div>
        <p className="hint">The song count is asked for, not promised: how long it really runs depends on where the transitions fall.</p>
      </section>
      )}
      {arc && (
      <section className="energy-arc" aria-label="Energy arc controls">
        <div className="energy-arc-heading">
          <div>
            <span className="energy-arc-title">Energy arc</span>
            <p className="hint">Draw the shape you’d like, or set each stop below. SelectaDJ aims for it as closely as your songs allow.</p>
          </div>
          <button type="button" onClick={() => setEnergyArc(null)} disabled={energyArc === null}>Use each mix’s arc</button>
        </div>
        <div className="chips energy-presets" role="group" aria-label="Ready-made energy shapes">
          {ARC_PRESETS.map((preset) => (
            <button
              key={preset.label}
              type="button"
              aria-pressed={JSON.stringify(energyArc) === JSON.stringify(preset.values)}
              onClick={() => setEnergyArc([...preset.values])}
            >{preset.label}</button>
          ))}
        </div>
        <EnergyHorizon
          values={arcPreview}
          source="intention"
          provisional={drawingNow}
          trail={arcTrail.trail}
          onPointerDown={(event) => {
            // Ignore explicitly secondary pointers; legacy/synthetic pointer events
            // may omit isPrimary or button, but still provide usable coordinates.
            if (event.isPrimary === false || event.button > 0 || drawing.current) return;
            drawing.current = { id: event.pointerId, previous: energyArc ? [...energyArc] : null };
            setDrawingNow(true);
            event.currentTarget.setPointerCapture?.(event.pointerId);
            drawArcAt(event);
            arcTrail.start(event);
          }}
          onPointerMove={(event) => {
            if (drawing.current?.id === event.pointerId && (event.buttons & 1)) {
              drawArcAt(event);
              arcTrail.add(event);
            }
          }}
          onPointerUp={(event) => {
            if (drawing.current?.id !== event.pointerId) return;
            drawArcAt(event);
            arcTrail.add(event);
            arcTrail.end();
            drawing.current = null;
            setDrawingNow(false);
            if (event.currentTarget.hasPointerCapture?.(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
          }}
          onPointerCancel={(event) => {
            if (drawing.current?.id !== event.pointerId) return;
            arcTrail.clear();
            setEnergyArc(drawing.current.previous);
            drawing.current = null;
            setDrawingNow(false);
          }}
          onLostPointerCapture={(event) => {
            if (drawing.current?.id !== event.pointerId) return;
            arcTrail.clear();
            setEnergyArc(drawing.current.previous);
            drawing.current = null;
            setDrawingNow(false);
          }}
        />
        <p className="hint" role="status">
          {drawingNow ? 'Drawing. Nothing is saved until you let go, and Escape puts the shape back.'
            : arcSaving ? 'Saving your shape…'
            : !arcSaved ? 'Your change was not saved. Try again; the previous setting is still on the server.'
              : energyArc === null ? 'Each mix uses its own shape.' : 'This is the shape you asked for, saved.'}
        </p>
        {!arcSaved && !arcSaving && !drawingNow && <button type="button" onClick={() => setArcAttempt((value) => value + 1)}>Try saving the shape again</button>}
        <div className="energy-arc-stops">
          {ARC_STOPS.map((stop, index) => (
            <label key={stop}>
              <span>{stop}</span>
              <input
                aria-label={`Energy arc ${stop.toLowerCase()}`}
                aria-valuetext={`${arcPreview[index]} out of 100`}
                type="range"
                min="0"
                max="100"
                value={arcPreview[index]}
                onChange={(event) => updateStop(index, Number(event.target.value))}
              />
              <input
                aria-label={`Energy arc ${stop.toLowerCase()} numeric value`}
                type="number"
                inputMode="numeric"
                min={0}
                max={100}
                step={1}
                value={arcPreview[index]}
                onChange={(event) => updateStop(index, Number(event.target.value))}
              />
            </label>
          ))}
        </div>
        {achieved && <figure className="achieved-arc">
          <figcaption className="energy-arc-title">What your current mix measured</figcaption>
          <EnergyHorizon values={achieved} source="measured" />
          <p className="hint">Current mix: relative energy from its quietest to its most energetic song. This uses this mix’s own range, so it is not a score against your requested arc.</p>
        </figure>}
      </section>
      )}

      {goal && (
      <section className="destination-control" aria-label="Mix destination">
        <label htmlFor="destination-search">Take me to</label>
        <input
          id="destination-search"
          type="search"
          value={destinationQuery}
          role="combobox"
          aria-autocomplete="list"
          aria-controls="destination-results"
          aria-expanded={destinationQuery.trim().length >= 2}
          aria-activedescendant={activeDestination >= 0 && destinationResults[activeDestination] ? `destination-option-${destinationResults[activeDestination].id}` : undefined}
          onChange={(event) => { setDestinationQuery(event.target.value); setActiveDestination(-1); }}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && destinationQuery) {
              event.preventDefault();
              event.stopPropagation();
              setDestinationQuery('');
              setActiveDestination(-1);
            } else if (destinationResults.length && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
              event.preventDefault();
              setActiveDestination((before) => (before + (event.key === 'ArrowDown' ? 1 : -1) + destinationResults.length) % destinationResults.length);
            } else if (event.key === 'Enter' && activeDestination >= 0 && destinationResults[activeDestination]) {
              event.preventDefault();
              void chooseDestination(destinationResults[activeDestination]);
            }
          }}
          placeholder="Search a mix-ready song"
          autoComplete="off"
        />
        {destination && (
          <div className="row wrap destination-selected">
            <span>Mixes will try to finish on <b>{destination.label}</b></span>
            <Action run={() => chooseDestination(null)}>Clear destination</Action>
          </div>
        )}
        {destinationQuery.trim().length >= 2 && (
          <ul id="destination-results" className="destination-results" role="listbox" aria-label="Destination songs">
            {destinationResults.map((song, index) => {
              const duplicate = destinationResults.some((other) => other.id !== song.id && other.title === song.title && other.artist === song.artist);
              return (
                <li key={song.id} id={`destination-option-${song.id}`} role="option" aria-selected={index === activeDestination}>
                  <Action run={() => chooseDestination(song)}>
                    {song.title ?? 'Untitled'} - {song.artist ?? 'Unknown artist'}{duplicate ? ` (song ${song.id})` : ''}
                  </Action>
                </li>
              );
            })}
            {destinationLoading && <li role="status" className="hint">Searching ready songs…</li>}
            {destinationFailed && <li><Problem retry={() => setDestinationAttempt((value) => value + 1)}>Couldn’t search ready songs.</Problem></li>}
            {!destinationLoading && !destinationFailed && !destinationResults.length && <li className="hint">No ready songs match yet.</li>}
          </ul>
        )}
        <p className="hint">If there’s no good way there from the rest of the mix, it finishes as near as it can. Clear it to let each mix decide.</p>
      </section>
      )}
    </Dialog>
  );
}
