import { useEffect, useState } from 'react';
import type { Api, OutputWire, SessionState, SessionView } from './usePlaybackDevice';
import { statusWords } from '../cloud/api';

// Which zone this browser is the speaker for (ADR-0443, `GET /api/zones/holding`). A device that
// holds a zone's playback lease is that venue's speaker, so the workspace switcher refuses to
// leave the organisation until the zone is handed back, and the server refuses personal
// "Play here" on the same browser (`holding_zone_lease`). The server reads this workspace's own
// device cookie, so the page doesn't need to know its device id; a browser with no device in the
// organisation holds nothing.

export const HOLDING_ROUTE = '/zones/holding';

/** The zone id this browser holds in `workspaceId`, or null. Never throws: a refusal, a missing
 * device or no network all read as "holding nothing", so the guard never blocks on an error. */
export async function heldZone(api: Api, workspaceId: string): Promise<string | null> {
  try {
    const answer = await api<{ zone_id?: unknown }>(HOLDING_ROUTE, {}, workspaceId);
    return typeof answer?.zone_id === 'string' && answer.zone_id ? answer.zone_id : null;
  } catch {
    return null;
  }
}

/** `heldZone` for a mounted page: asks again whenever `workspaceId` or `refreshKey` changes
 * (the business shell passes its last refresh time). Null while unknown. */
export function useHeldZone(api: Api, workspaceId: string | null | undefined, refreshKey?: unknown): string | null {
  const [zoneId, setZoneId] = useState<string | null>(null);
  useEffect(() => {
    if (!workspaceId) { setZoneId(null); return; }
    let live = true;
    void heldZone(api, workspaceId).then((found) => { if (live) setZoneId(found); });
    return () => { live = false; };
  }, [api, workspaceId, refreshKey]);
  return zoneId;
}

/** The words the switcher names a held zone by: its name when this page lists it, else "a zone"
 * (the switcher's own generic sentence). Null when nothing is held. */
export function heldZoneName(zoneId: string | null, zones: { id: string; name: string }[]): string | null {
  if (!zoneId) return null;
  return zones.find((zone) => zone.id === zoneId)?.name ?? 'a zone';
}

// The zone playback calls (ADR-0443) that Play here (useZoneSpeaker.ts) uses.

// Typed calls to the zone playback routes (ADR-0443). A business workspace has one playback
// session per zone; these mirror the personal /playback routes with the zone in the path. Every
// call names the organisation's workspace (X-Workspace-ID) through the injected `Api`, the same
// helper the rest of the cloud app uses. `fetchApi` builds such an `Api` over any fetch, so tests
// (and pages outside CloudApp) can inject one.

export type ZoneSessionState = SessionState & {
  zone_id: string;
  /** Zone volume, 0 to 100, already within the zone's cap. The speaker applies it as gain. */
  volume: number;
  /** Set while a stand-in speaker (a staff phone or the standby) should hand back. */
  hand_back_to_device_id: string | null;
};
export type ZoneSessionView = Omit<SessionView, 'session'> & { session: ZoneSessionState | null };
export type ZoneSummary = {
  zone_id: string;
  zone_name: string;
  venue_id: string;
  venue_name: string;
  status: string;
  session: ZoneSessionState | null;
  speaker_name: string | null;
  speaker_is_person: boolean;
};
export type HeartbeatBody = { device_id: string; song_index: number; offset_ms: number; state?: 'playing' | 'paused' | 'stopped'; seq?: number; mix_revision_id?: string; fence?: number; output_status?: OutputWire; output_verified_at?: number };
export type HeartbeatAnswer = { outcome: string; position_accepted?: boolean; previous_device_id?: string | null; hand_back_to_device_id?: string | null; playing_zone_id?: string | null; playing_zone_name?: string | null; session: ZoneSessionState; server_time: number; envelope_key?: string | null; delivered?: string[]; missed?: unknown[] };
export type TakeOverAnswer = { session: ZoneSessionState; previous_device: { id: string; name: string } | null; server_time: number; envelope_key?: string | null; missed?: unknown[] };
export type ReconnectAnswer = { action: string; session: ZoneSessionState | null; message: string | null; server_time: number; envelope_key?: string | null; delivered?: string[]; missed?: unknown[] };
export type CommandBody = { device_id: string; command: string; args?: Record<string, unknown>; based_on_seq: number; idempotency_key: string; fence?: number; ttl_seconds?: number };
export type AckBody = { device_id: string; result: 'applied' | 'unavailable_here'; signature?: string; song_id?: number };

/** Refusal codes the zone routes answer with. */
export type ZoneErrorCode =
  | 'device_in_other_zone' | 'person_speaker_off' | 'zone_paused' | 'stale_command' | 'confirm_needed'
  | 'not_found' | string;

/** A refused zone call. `code` is the server's code (404 with none becomes `not_found`);
 * `zoneId` is the other zone for `device_in_other_zone`. */
export class ZonePlaybackError extends Error {
  constructor(message: string, readonly status: number, readonly code: ZoneErrorCode | undefined, readonly zoneId: string | null = null, readonly payload?: unknown) {
    super(message);
    this.name = 'ZonePlaybackError';
  }
}

const enc = encodeURIComponent;
export const ZONE_ROUTES = {
  list: '/zones/playback',
  session: (zoneId: string, deviceId: string) => `/zones/${enc(zoneId)}/playback/session?device_id=${enc(deviceId)}`,
  action: (zoneId: string, name: 'heartbeat' | 'take-over' | 'reconnect' | 'commands' | 'hand-back') => `/zones/${enc(zoneId)}/playback/${name}`,
} as const;

/** The refusal's detail object, wherever the server put it (FastAPI nests it under `detail`). */
function detailOf(payload: unknown): Record<string, unknown> {
  if (!payload || typeof payload !== 'object') return {};
  const detail = (payload as { detail?: unknown }).detail;
  if (detail && typeof detail === 'object') return detail as Record<string, unknown>;
  return payload as Record<string, unknown>;
}

/** Turn whatever the Api threw into a ZonePlaybackError, keeping its status, code and message. */
export function toZoneError(problem: unknown): ZonePlaybackError {
  if (problem instanceof ZonePlaybackError) return problem;
  const raw = (problem ?? {}) as { message?: string; status?: number; code?: string; payload?: unknown };
  const detail = detailOf(raw.payload);
  const status = typeof raw.status === 'number' ? raw.status : 0;
  const code = raw.code ?? (typeof detail.code === 'string' ? detail.code : undefined) ?? (status === 404 ? 'not_found' : undefined);
  const zoneId = typeof detail.zone_id === 'string' ? detail.zone_id : null;
  const message = typeof detail.message === 'string' ? detail.message : (raw.message || statusWords(status));
  return new ZonePlaybackError(message, status, code, zoneId, raw.payload);
}

/** An `Api` over a given fetch: JSON in and out, X-Workspace-ID set, refusals thrown with
 * `status`, `code` and `payload` like CloudApp's helper. */
export function fetchApi(fetchImpl: typeof fetch, base = '/api', headers: Record<string, string> = {}): Api {
  return async <T,>(path: string, init: RequestInit = {}, workspaceId?: string): Promise<T> => {
    const sent = new Headers(init.headers);
    for (const [name, value] of Object.entries(headers)) sent.set(name, value);
    if (workspaceId) sent.set('X-Workspace-ID', workspaceId);
    if (init.body && !sent.has('Content-Type')) sent.set('Content-Type', 'application/json');
    const response = await fetchImpl(`${base}${path}`, { ...init, headers: sent });
    const payload = response.status === 204 ? null : await response.json().catch(() => null); // a body that is not JSON reads as empty; the status below decides
    if (!response.ok) {
      const detail = detailOf(payload);
      const code = typeof detail.code === 'string' ? detail.code : undefined;
      const message = typeof detail.message === 'string' ? detail.message : statusWords(response.status);
      throw new ZonePlaybackError(message, response.status, code ?? (response.status === 404 ? 'not_found' : undefined), typeof detail.zone_id === 'string' ? detail.zone_id : null, payload);
    }
    return payload as T;
  };
}

/** The zone playback calls for one organisation workspace. Every refusal is a ZonePlaybackError. */
export function zonePlayback(api: Api, workspaceId: string) {
  const call = async <T,>(path: string, body?: unknown): Promise<T> => {
    const init: RequestInit = body === undefined ? {} : { method: 'POST', body: JSON.stringify(body) };
    try { return await api<T>(path, init, workspaceId); } catch (problem) { throw toZoneError(problem); }
  };
  return {
    zones: () => call<{ zones: ZoneSummary[] }>(ZONE_ROUTES.list).then((answer) => answer.zones),
    session: (zoneId: string, deviceId: string) => call<ZoneSessionView>(ZONE_ROUTES.session(zoneId, deviceId)),
    heartbeat: (zoneId: string, body: HeartbeatBody) => call<HeartbeatAnswer>(ZONE_ROUTES.action(zoneId, 'heartbeat'), body),
    /** Play here. Without `confirm`, a zone whose kiosk is playing answers `confirm_needed`. */
    takeOver: (zoneId: string, deviceId: string, opts: { startPlaying?: boolean; confirm?: boolean } = {}) =>
      call<TakeOverAnswer>(ZONE_ROUTES.action(zoneId, 'take-over'), { device_id: deviceId, start_playing: opts.startPlaying ?? true, confirm: opts.confirm ?? false }),
    reconnect: (zoneId: string, deviceId: string) => call<ReconnectAnswer>(ZONE_ROUTES.action(zoneId, 'reconnect'), { device_id: deviceId }),
    command: (zoneId: string, body: CommandBody) => call<unknown>(ZONE_ROUTES.action(zoneId, 'commands'), body),
    ack: (zoneId: string, commandId: string, body: AckBody) =>
      call<{ command_id: string; ack_result: string; audible: false }>(
        `${ZONE_ROUTES.action(zoneId, 'commands')}/${enc(commandId)}/ack`, body,
      ),
    /** Zone volume, 0 to 100; the server clamps it to the zone's cap. */
    setVolume: (zoneId: string, deviceId: string, volume: number, basedOnSeq: number, idempotencyKey: string, fence?: number) =>
      call<unknown>(ZONE_ROUTES.action(zoneId, 'commands'), {
        device_id: deviceId, command: 'set_volume', args: { volume: Math.max(0, Math.min(100, Math.round(volume))) }, based_on_seq: basedOnSeq, idempotency_key: idempotencyKey, ttl_seconds: 60, ...(fence === undefined ? {} : { fence }),
      }),
    /** "Hand back to Bar player": give the lease back with where the music is now. */
    handBack: (zoneId: string, deviceId: string, songIndex: number, offsetMs: number) =>
      call<unknown>(ZONE_ROUTES.action(zoneId, 'hand-back'), { device_id: deviceId, song_index: songIndex, offset_ms: offsetMs }),
  };
}
