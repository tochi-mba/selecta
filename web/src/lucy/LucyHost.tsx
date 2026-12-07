import { randomId } from '../ids';
import { errorText } from '../errors';
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, MixData, type Request } from '../api';
import { flagOn, useFlags } from '../flags';
import type { PlayerLike } from '../playerContract';
import { navigate } from '../router';
import { useApi } from '../requestContext';
import { prefs } from '../state/prefs';
import { anOverlayIsOpen, shortcutFor } from '../state/shortcuts';
import { showProblem } from '../ui/toasts';
import { lucy, lucyTransport } from './client';
import { moodFromView, OUTCOME_MS, type FaceOutcome, type Mood } from './face/moods';
import { serializePageContext, type LucyPageContext } from './pageStarters';
import { EMPTY_VIEW, isRunActive, type LucyView } from './reducer';
import type { StreamState } from './stream';
import type { ChatAction, LucyStatus, Revision } from './types';
import { useConversation, type LoadState } from './useConversation';

type LucyOverlayMode = 'closed' | 'spotlight' | 'drawer' | 'booth';

type LucyHostValue = {
  /** Whether omnipresent Lucy is enabled in this build and shell mode. */
  available: boolean;
  mode: LucyOverlayMode;
  conversationId: string | null;
  status: LucyStatus | null;
  view: LucyView;
  revision: Revision | null;
  load: LoadState;
  stream: StreamState | null;
  running: boolean;
  sending: boolean;
  sendError: string;
  mood: Mood;
  /** Short live step label for the minimized Background Runner pill, or null when idle. */
  runnerNote: string | null;
  pageContext: LucyPageContext | null;
  detachedContext: boolean;
  draft: string;
  composing: boolean;
  setDraft: (text: string) => void;
  setComposing: (active: boolean) => void;
  setConversationId: (id: string | null) => void;
  setPageContext: (ctx: LucyPageContext | null) => void;
  detachContext: () => void;
  openDrawer: (options?: { prompt?: string; context?: LucyPageContext | null }) => void;
  openSpotlight: (options?: { prompt?: string }) => void;
  openBooth: () => void;
  close: () => void;
  openFullView: () => void;
  send: (textOverride?: string) => Promise<void>;
  stop: () => Promise<void>;
  startNew: () => void;
  reload: () => void;
  adopt: (revision: Revision) => void;
  older: () => Promise<void>;
  /** An action as a reply just gave it (lucy.actions). */
  adoptAction: (action: ChatAction) => void;
  player: PlayerLike;
  setMixData: (data: MixData) => void;
  request?: Request;
  usageRequest?: Request;
  settingsPanel?: ReactNode;
  refreshMix: () => Promise<void>;
};

const LucyHostContext = createContext<LucyHostValue | null>(null);

const NOOP_HOST: LucyHostValue = {
  available: false,
  mode: 'closed',
  conversationId: null,
  status: null,
  view: EMPTY_VIEW,
  revision: null,
  load: { state: 'idle', message: '' },
  stream: null,
  running: false,
  sending: false,
  sendError: '',
  mood: 'asleep',
  runnerNote: null,
  pageContext: null,
  detachedContext: false,
  draft: '',
  composing: false,
  setDraft: () => {},
  setComposing: () => {},
  setConversationId: () => {},
  setPageContext: () => {},
  detachContext: () => {},
  openDrawer: () => {},
  openSpotlight: () => {},
  openBooth: () => {},
  close: () => {},
  openFullView: () => {},
  send: async () => {},
  stop: async () => {},
  startNew: () => {},
  reload: () => {},
  adopt: () => {},
  older: async () => {},
  adoptAction: () => {},
  player: null as unknown as PlayerLike,
  setMixData: () => {},
  refreshMix: async () => {},
};

/** Global persistent host for Lucy across every route so conversations, background runs,
 * and expressive face mood survive navigation without interrupting playback. */
export function LucyHostProvider({
  children,
  player,
  setMixData,
  request,
  usageRequest,
  settingsPanel,
}: {
  children: ReactNode;
  player: PlayerLike;
  setMixData: (data: MixData) => void;
  request?: Request;
  usageRequest?: Request;
  settingsPanel?: ReactNode;
}) {
  const on = useFlags();
  const { get } = useApi(request);
  const available = on('lucy') && on('lucy.everywhere') && (!lucyTransport() || on('lucy.cloud_conversation'));

  const [mode, setMode] = useState<LucyOverlayMode>('closed');
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [status, setStatus] = useState<LucyStatus | null>(null);
  const [pageContext, setPageContextState] = useState<LucyPageContext | null>(null);
  const [detachedContext, setDetachedContext] = useState(false);
  const [draft, setDraft] = useState('');
  const [composing, setComposing] = useState(false);
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState('');
  const [outcome, setOutcome] = useState<FaceOutcome | null>(null);
  const [, setTick] = useState(0);

  const noopSummary = useCallback(() => {}, []);
  const convo = useConversation(available ? conversationId : null, noopSummary);
  const { view, revision } = convo;
  const running = isRunActive(view.run);

  // Read Lucy's status lazily the first time an overlay opens or a conversation is active.
  useEffect(() => {
    if (!available || (mode === 'closed' && !conversationId)) return;
    let live = true;
    void lucy.status().then((next) => {
      if (live) setStatus(next);
    }).catch(() => undefined); // status stays as last read, and the next open reads it again
    return () => { live = false; };
  }, [available, mode, conversationId]);

  // Track short turn completion outcomes so Lucy's face flashes done/failed cleanly for OUTCOME_MS.
  const prevRunning = useRef(false);
  useEffect(() => {
    if (prevRunning.current && !running) {
      const state = view.run?.state;
      const kind: FaceOutcome['kind'] =
        state === 'failed' ? 'failed' : state === 'interrupted' || state === 'cancelled' ? 'blocked' : 'done';
      setOutcome({ kind, at: Date.now() });
    }
    prevRunning.current = running;
  }, [running, view.run?.state]);

  useEffect(() => {
    if (!outcome) return undefined;
    const left = Math.max(0, OUTCOME_MS - (Date.now() - outcome.at));
    const timer = window.setTimeout(() => {
      setOutcome(null);
      setTick((n) => n + 1);
    }, left + 40);
    return () => window.clearTimeout(timer);
  }, [outcome]);

  const setPageContext = useCallback((next: LucyPageContext | null) => {
    setPageContextState((prev) => {
      if (prev?.surface !== next?.surface) setDetachedContext(false);
      return next;
    });
  }, []);

  const detachContext = useCallback(() => setDetachedContext(true), []);

  const openDrawer = useCallback((options?: { prompt?: string; context?: LucyPageContext | null }) => {
    if (options?.context !== undefined) {
      setPageContextState(options.context);
      setDetachedContext(false);
    }
    if (options?.prompt) setDraft(options.prompt);
    setSendError('');
    setMode('drawer');
  }, []);

  const openSpotlight = useCallback((options?: { prompt?: string }) => {
    if (options?.prompt) setDraft(options.prompt);
    setSendError('');
    setMode('spotlight');
  }, []);

  const openBooth = useCallback(() => {
    setSendError('');
    setMode('booth');
  }, []);

  const close = useCallback(() => setMode('closed'), []);

  // Global keyboard entry: L toggles the Co-Pilot Drawer, Shift+L opens Spotlight Quick-Ask.
  useEffect(() => {
    if (!available) return undefined;
    const onKey = (event: KeyboardEvent) => {
      const id = shortcutFor(event);
      if (id !== 'lucyDrawer' && id !== 'lucySpotlight') return;
      if (!prefs().singleKeys || anOverlayIsOpen()) return;
      event.preventDefault();
      if (id === 'lucySpotlight') openSpotlight();
      else setMode((current) => (current === 'drawer' ? 'closed' : 'drawer'));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [available, openSpotlight]);

  const openFullView = useCallback(() => {
    setMode('closed');
    navigate(conversationId ? `/mixes/lucy/${conversationId}` : '/mixes/lucy');
  }, [conversationId]);

  const startNew = useCallback(() => {
    setConversationId(null);
    setDraft('');
    setSendError('');
    setOutcome(null);
    setDetachedContext(false);
  }, []);

  const send = useCallback(async (textOverride?: string) => {
    const words = (textOverride ?? draft).trim();
    if (!words || sending) return;
    setSending(true);
    setSendError('');
    const activeCtx = detachedContext ? null : pageContext;
    try {
      let target = conversationId;
      if (!target) {
        const scope =
          activeCtx?.scopeKind === 'current'
            ? { kind: 'current' as const }
            : activeCtx?.scopeKind === 'draft' && typeof activeCtx.draftId === 'number'
              ? { kind: 'draft' as const, draft: activeCtx.draftId }
              : undefined;
        const created = await lucy.createConversation(scope ? { scope } : {});
        target = created.id;
        setConversationId(target);
      }
      await lucy.sendTurn(target, {
        client_id: randomId(),
        text: words,
        expected_revision: view.proposal?.currentId ?? null,
        page_context: serializePageContext(activeCtx),
      });
      if (textOverride === undefined) setDraft('');
    } catch (error) {
      setSendError(error instanceof ApiError ? error.message : errorText(error) || 'Could not reach Lucy.');
      setOutcome({ kind: 'failed', at: Date.now() });
    } finally {
      setSending(false);
    }
  }, [conversationId, detachedContext, draft, pageContext, sending, view.proposal?.currentId]);

  const stop = useCallback(async () => {
    if (!conversationId) return;
    // the booth and the spotlight press Stop without waiting, so a stop that fails is said here
    await lucy.stop(conversationId).catch((error: Error) => { showProblem(error.message || 'Lucy didn’t stop. Try again.'); });
  }, [conversationId]);

  const refreshMix = useCallback(async () => {
    try {
      const next = await get<MixData>('/mix');
      setMixData(next);
    } catch {
      // keep existing mix view when refresh races
    }
  }, [get, setMixData]);

  const hasCommit = Object.values(view.commits).some((c) => c.status === 'committed');
  const mood = useMemo(() => {
    const awake = mode !== 'closed' || running || sending || Boolean(outcome) || (!!view.proposal && !hasCommit);
    return moodFromView(view, {
      enabled: available && (status?.enabled ?? true),
      awake,
      stream: convo.stream ?? 'idle',
      composing,
      sending,
      outcome,
    });
  }, [available, composing, convo.stream, hasCommit, mode, outcome, running, sending, status?.enabled, view]);

  const runnerNote = useMemo(() => {
    if (mode !== 'closed' || !conversationId) return null;
    if (running) {
      const liveCard = Object.values(view.cards).find((c) => c.status === 'running') ??
        Object.values(view.cards).find((c) => c.status === 'queued');
      return liveCard?.title || 'Lucy is thinking';
    }
    if (view.permissions.some((p) => p.status === 'pending')) return 'Needs approval';
    if (flagOn('lucy.actions') && view.actions.some((action) => action.status === 'pending')) return 'Needs you';
    if (view.proposal && !hasCommit) return 'Mix ready · Review';
    if (outcome?.kind === 'done') return 'Done';
    if (outcome?.kind === 'failed') return 'Needs attention';
    return null;
  }, [conversationId, hasCommit, mode, outcome?.kind, running, view.cards, view.permissions, view.proposal, view.actions]);

  const value = useMemo<LucyHostValue>(() => ({
    available,
    mode,
    conversationId,
    status,
    view,
    revision,
    load: convo.load,
    stream: convo.stream,
    running,
    sending,
    sendError,
    mood,
    runnerNote,
    pageContext,
    detachedContext,
    draft,
    composing,
    setDraft,
    setComposing,
    setConversationId,
    setPageContext,
    detachContext,
    openDrawer,
    openSpotlight,
    openBooth,
    close,
    openFullView,
    send,
    stop,
    startNew,
    reload: convo.reload,
    adopt: convo.adopt,
    older: convo.older,
    adoptAction: convo.adoptAction,
    player,
    setMixData,
    request,
    usageRequest,
    settingsPanel,
    refreshMix,
  }), [
    available, mode, conversationId, status, view, revision, convo.load, convo.stream, running, sending,
    sendError, mood, runnerNote, pageContext, detachedContext, draft, composing, setPageContext,
    detachContext, openDrawer, openSpotlight, openBooth, close, openFullView, send, stop, startNew,
    convo.reload, convo.adopt, convo.older, convo.adoptAction, player, setMixData, request, usageRequest, settingsPanel, refreshMix,
  ]);

  return <LucyHostContext.Provider value={value}>{children}</LucyHostContext.Provider>;
}

export function useLucyHost(): LucyHostValue {
  return useContext(LucyHostContext) ?? NOOP_HOST;
}

/** Called by individual Selecta pages (Listen, Studio, Library, Rooms, Harmonic) so Lucy
 * always knows what is on screen right now without forcing navigation. `enabled` false sends
 * nothing at all (a page whose own flag is off). */
export function useLucyPageContext(ctx: LucyPageContext | null, enabled = true) {
  const { setPageContext } = useLucyHost();
  const key = ctx ? JSON.stringify(ctx) : '';
  useEffect(() => {
    if (!enabled || !flagOn('lucy.everywhere')) return undefined;
    setPageContext(ctx);
    return () => setPageContext(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, key, setPageContext]);
}
