import { countOf } from '../ui/format';
import { errorText } from '../errors';
import { words } from '../copy';
import { ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { HolderContext } from '../devices/controller';
import { RemoteSelection } from './RemoteSelection';
import { useVisiblePoll } from '../ui/useVisiblePoll';
import { answerWithin, ApiError, LibraryPage, LibrarySong, MixData, problemKind } from '../api';
import { useApi } from '../requestContext';
import { flagListed, Gate, useFlags, visible } from '../flags';
import { analysisWords, askedToAnalyse } from '../lib';
import { setQuery as setAddressQuery, useQueryParam } from '../router';
import { setPrefs, usePrefs } from '../state/prefs';
import { orderOf } from '../state/readiness';
import { operationId } from '../state/async';
import { Action, Dialog, Problem } from '../ui/controls';
import { Skeleton } from '../ui/Skeleton';
import { SearchField } from '../ui/primitives';
import { BrowserLibraryEmpty, BrowserLibraryHead, BrowserLibraryMeta, BrowserLibraryToolbar, type LibraryBrowserChrome } from './LibraryBrowser';
import { useTaste } from '../cloud/taste';
import { LibraryRow, LibraryRowActions } from './LibraryRow';
import { isKeptNowhere, LibraryPlacesContext, placeChips, placeFilter, placeLabel, placeSort, placeSorts, pressPlace, RemoveFromCloud, RemoveFromCloudDialog, RemoveFromLibrary, RemoveFromLibraryDialog } from './LibraryPlaces';
import { hasEarlyLibrary, libraryUrl, takeEarlyLibrary } from './libraryPrefetch';
import { batchLines, batchWords } from './libraryBatchWords';
import { ViewProps } from './shared';
import { SongDetails } from './SongDetails';
import { flushSync } from 'react-dom';
import { flip } from '../feel/flip';
import { chooseDensity } from '../ui/densityMorph';
import { INDICATOR_CLASS, useSlidingIndicator } from '../feel/indicator';
import { RollingCount, useArrivalFlash, useFeelOn, visibleRows } from './feelPieces';
import { cascadeTicks, openFromRow, useRowSwipe } from './feelLibrary';
import { localPreview, RowPreviewProvider } from './rowPreview';
import { LucyPageHooks } from './LucyHookButton';

/** How many songs the list shows, in the words the count line has always used. */
const countWords = (shown: number, total: number, grouped: boolean) => {
  const number = (value: number) => (grouped ? value.toLocaleString() : String(value));
  return shown < total ? `Showing ${number(shown)} of ${number(total)} songs` : `${number(total)} song${total === 1 ? '' : 's'}`;
};

/** `measures`: only where SelectaDJ analyses songs; a browser library is never analysed.
 * `browserOnly`: only in browser-first Cloud, where songs live on several devices (ADR-0475 R6). */
const FILTERS: ({ name: string; label: string; measures?: true; browserOnly?: true } & Gate)[] = [
  { name: 'all', label: 'Everything' },
  { name: 'ready', label: 'Ready' },
  { name: 'playable_now', label: 'Can play now', browserOnly: true },
  { name: 'not_yet', label: 'Not analysed yet', measures: true },
  { name: 'attention', label: 'Needs attention' },
  { name: 'priority', label: 'Priority list', flag: 'library.priority', measures: true },
  { name: 'set_aside', label: 'Set aside' },
  // learning.favourites: the songs with a heart (Cloud keeps favourites; Local mode has none)
  { name: 'favourites', label: 'Favourites', flag: 'learning.favourites', browserOnly: true },
];

const ALL_SORTS: ({ name: string; label: string } & Gate)[] = [
  { name: 'title', label: 'Title' },
  { name: 'artist', label: 'Artist' },
  // library.album_year: from the files' own tags
  { name: 'album', label: 'Album', flag: 'library.album_year' },
  { name: 'year', label: 'Year', flag: 'library.album_year' },
  { name: 'tempo', label: 'Tempo' },
  { name: 'recent', label: 'Newest first' },
];
const shownSorts = () => visible(ALL_SORTS);

const PAGE_SIZE = 100;
// the server's own limit on one page, which keeps refreshing what's on screen cheap
const MOST_REFRESHED = 200;

/** LX-0341-02: a count from the server, or plainly "not known yet" when the server didn't say. */
function Counter({ value, words }: { value: number | undefined; words: string }) {
  return Number.isFinite(value)
    ? <span><b>{(value as number).toLocaleString()}</b> {words}</span>
    : <span>{words[0].toUpperCase() + words.slice(1)}: <b>not known yet</b></span>;
}

const pagesFrom = (text: string | null) => {
  const pages = Number(text);
  return Number.isInteger(pages) && pages > 1 ? Math.min(pages, 200) : 1;
};

/** `lead`: what a shell puts first under the header, such as connecting music again in a browser.
 * `tail`: what it puts after the songs, inside the same page column.
 * `browser`: browser-first Cloud's frame (header, toolbar, selection bar); local mode never sets it. */
export function Library({ mix, now, player, setMixData, setView, notify, status, refreshMix, refreshStatus, request, analysisAvailable = true, lead, tail, browser, playOn }: ViewProps & { lead?: ReactNode; tail?: ReactNode; browser?: LibraryBrowserChrome }) {
  // ADR-0462: every read and write on this page goes through the injected request.
  const { get, post } = useApi(request);
  const query = useQueryParam('q') ?? '';
  // S4-0105-10: only filters the server supports count, so an old or hand-typed `?show=genre` (or
  // tempo, key) never reads as a filter that exists; it shows everything instead.
  const shown = useQueryParam('show') ?? 'all';
  // library.places: a Cloud shell with a cloud library filters and sorts by place, and Set aside
  // combines with a place (`aside=1`); everywhere else the filters are as before
  const placesChrome = useContext(LibraryPlacesContext);
  const places = browser ? placesChrome : null;
  const asideAsked = useQueryParam('aside') === '1';
  const placed = places ? placeFilter(shown, asideAsked) : null;
  // learning.favourites: the Favourites filter, once the account's favourites are known (Cloud only)
  const favouritesShown = useTaste().favourites;
  const shownFilters = visible(FILTERS).filter((option) => option.name !== 'favourites' || favouritesShown);
  const filter = placed ? placed.state : FILTERS.some((option) => option.name === shown && (option.name !== 'favourites' || favouritesShown)) ? shown : 'all';
  const sortAsked = useQueryParam('sort') ?? 'title';
  const sort = placed ? placeSort(sortAsked, placed) : sortAsked;
  const asideView = filter === 'set_aside' || filter.startsWith('set_aside:');
  const pagesAsked = useQueryParam('pages');
  const pagesWanted = useRef(pagesFrom(pagesAsked));
  const pagesJustAppended = useRef<number | null>(null);
  // Cursor for each loaded page. Poll whichever deep page is actually in
  // view, not always the last page added (which may be far off screen).
  const pageCursors = useRef<(string | null)[]>([null]);
  // IDs, not row positions, identify a page: cursor pages can overlap during
  // background analysis, and deduplicating rows changes their index.
  const pageBySong = useRef(new Map<number, number>());
  const listRef = useRef<HTMLUListElement>(null);
  // the feel (ADR-0477): the filter strip's sliding mark, and a page of Show more that must not glow
  const filterStrip = useRef<HTMLDivElement>(null);
  useSlidingIndicator(filterStrip, '[aria-pressed="true"]');
  const appending = useRef(false);
  // a finger drawn across a phone row opens its actions or ticks it (one set of listeners on the list)
  useRowSwipe(listRef);
  // the search's words are marked in the rows only while some part of the feel is on
  const marking = useFeelOn();
  const selectionEntryRef = useRef<HTMLButtonElement>(null);
  pagesWanted.current = pagesFrom(pagesAsked);
  const [typed, setTyped] = useState(query);
  const [searching, setSearching] = useState(true);
  // Ignore the echo of our own debounced URL update: a slow render can otherwise
  // replace newer keystrokes with a shorter query while the user is still typing.
  const ownSearchEcho = useRef<string | null>(null);
  // S4-0111-05: a search typed here has already waited for the typing to pause, so it is asked for at once
  const typedSearch = useRef<string | null>(null);
  useEffect(() => {
    if (ownSearchEcho.current === query) {
      ownSearchEcho.current = null;
      return;
    }
    ownSearchEcho.current = null;
    setTyped(query);
  }, [query]);
  const [rows, setRows] = useState<LibrarySong[] | null>(null);
  const [total, setTotal] = useState(0);
  const [next, setNext] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  // T0013: a server fault says so, apart from a dropped connection
  const [serverFault, setServerFault] = useState(false);
  const [pageProblem, setPageProblem] = useState('');
  const [opened, setOpened] = useState<number | null>(null);
  const preferences = usePrefs();
  const line = status.analysing ?? [];
  const asked = useRef(0);
  // Keep old search pages out of the committed result list while a newer URL
  // query/filter/sort is loading. This is distinct from refreshing the same list.
  const searchIdentity = JSON.stringify([query, filter, sort]);
  // Selection is scoped to the exact loaded result depth as well as search/sort.
  const selectionIdentity = JSON.stringify([query, filter, sort, pagesAsked]);
  const [resolvedIdentity, setResolvedIdentity] = useState<string | null>(null);
  const committedRows = searchIdentity === resolvedIdentity ? rows : null;
  // A selection belongs to an exact search/filter/sort result. Changing any
  // dimension invalidates it rather than selecting a different filtered row.
  const [batchSelection, setBatchSelection] = useState<{ identity: string; ids: number[] }>({ identity: '', ids: [] });
  const selectedIds = batchSelection.identity === selectionIdentity ? batchSelection.ids : [];
  // FP-0267-06: a changed result drops the old selection for good, so returning to an earlier
  // search (Back) shows fresh rows with nothing ticked, never the old IDs re-attached.
  useEffect(() => {
    setBatchSelection((before) => (before.identity === selectionIdentity ? before : { identity: selectionIdentity, ids: [] }));
  }, [selectionIdentity]);
  // A selected set keeps 20k-item row scans O(n), not O(n × 200), as playback updates arrive.
  const selectedIdSet = useMemo(() => new Set(selectedIds), [batchSelection, selectionIdentity]);
  type BatchAction = 'prioritize' | 'deprioritize' | 'never' | 'allow';
  const [confirmBatch, setConfirmBatch] = useState<{
    action: BatchAction; identity: string;
    songs: { id: number; title: string; artist: string; priority: boolean; never: boolean }[];
  } | null>(null);
  const visibleSelected = useMemo(() => (committedRows ?? []).filter((song) => selectedIdSet.has(song.id)), [committedRows, selectedIdSet]);
  // songs that join the list while it is shown (an import checking them in) glow once, on screen only
  const shownIds = useMemo(() => committedRows?.map((song) => song.id) ?? null, [committedRows]);
  useArrivalFlash(listRef, shownIds, searchIdentity, appending);
  // GP-0258-03: Shift with a checkbox selects every loaded recording between the last one chosen and
  // this one, in the order shown, never past the 200 limit. The anchor is read outside the updater.
  const lastToggled = useRef<number | null>(null);
  const toggleBatch = (id: number, range = false) => {
    const anchor = lastToggled.current;
    lastToggled.current = id;
    const order = (committedRows ?? []).map((song) => song.id);
    const from = anchor === null ? -1 : order.indexOf(anchor);
    const to = order.indexOf(id);
    setBatchSelection((before) => {
      const ids = before.identity === selectionIdentity ? before.ids : [];
      if (range && from >= 0 && to >= 0 && from !== to) {
        const next = [...ids];
        for (const songId of order.slice(Math.min(from, to), Math.max(from, to) + 1)) {
          if (!next.includes(songId) && next.length < 200) next.push(songId);
        }
        return { identity: selectionIdentity, ids: next };
      }
      return { identity: selectionIdentity, ids: ids.includes(id) ? ids.filter((known) => known !== id) : ids.length >= 200 ? ids : [...ids, id] };
    });
  };
  const askBatch = (action: BatchAction) => {
    if (!visibleSelected.length || searching || failed) return;
    setConfirmBatch({
      action, identity: selectionIdentity,
      songs: visibleSelected.map((song) => ({
        id: song.id, title: song.title ?? 'Untitled', artist: song.artist ?? 'Unknown artist',
        priority: song.priority, never: song.never,
      })),
    });
  };
  const applyBatch = async () => {
    const wanted = confirmBatch;
    if (!wanted || wanted.identity !== selectionIdentity || searching || failed) {
      setConfirmBatch(null);
      return;
    }
    const done = await post<{ previous?: { id: number; priority: number }[] }>('/library/batch', {
      action: wanted.action,
      entries: wanted.songs.map((song) => ({
        id: song.id,
        expected: wanted.action === 'prioritize' || wanted.action === 'deprioritize' ? song.priority : song.never,
      })),
    });
    setConfirmBatch(null);
    setBatchSelection({ identity: selectionIdentity, ids: [] });
    window.requestAnimationFrame(() => {
      // The dialog button has gone away. Restore focus only if the user hasn't
      // moved it elsewhere while this frame was pending (for example, to search).
      if (document.activeElement === document.body) selectionEntryRef.current?.focus();
    });
    // GP-0258-07: Undo is offered only for songs this batch really changed, and puts back exactly
    // those. The server refuses it whole if any of them has changed again since.
    const priority = wanted.action === 'prioritize' || wanted.action === 'deprioritize';
    const target = wanted.action === 'prioritize' || wanted.action === 'never';
    const changedSongs = wanted.songs.filter((song) => (priority ? song.priority : song.never) !== target);
    const inverse = { prioritize: 'deprioritize', deprioritize: 'prioritize', never: 'allow', allow: 'never' }[wanted.action];
    // A priority batch puts back each song's own earlier priority, as the server reported it, so a
    // value other than 0 or 100 isn't flattened to 0. A server that doesn't report it gets the inverse.
    const before = new Map((done?.previous ?? []).map((entry) => [entry.id, entry.priority]));
    const restore = priority && changedSongs.every((song) => before.has(song.id));
    notify(batchWords(wanted.action, wanted.songs.length).done, changedSongs.length ? async () => {
      await post('/library/batch', restore
        ? { action: 'restore_priority', entries: changedSongs.map((song) => ({ id: song.id, expected: target, priority: before.get(song.id) })) }
        : { action: inverse, entries: changedSongs.map((song) => ({ id: song.id, expected: target })) });
      // the search on screen when Undo is pressed, which may be newer than the one the batch ran in
      await loadNow.current();
    } : undefined);
    await load();
  };


  const url = useCallback((after?: string | null, limit = PAGE_SIZE) => libraryUrl(query, filter, sort, after, limit), [query, filter, sort]);

  // Only the newest search can answer, however the answers arrive. Coming back to a list that had been
  // shown further down loads as many pages as it had, one after another, in the same order.
  const load = useCallback(async () => {
    asked.current += 1;
    const mine = asked.current;
    try {
      const found = new Map<number, LibrarySong>();
      const pagesBySong = new Map<number, number>();
      const cursors: (string | null)[] = [];
      let after: string | null = null;
      let count = 0;
      for (let page = 0; page < pagesWanted.current; page += 1) {
        cursors.push(after);
        // MI-0162-04: the first page may already be on its way, asked for as the app opened
        const answer: LibraryPage = await ((page === 0 ? takeEarlyLibrary(url(after)) : null) ?? get<LibraryPage>(url(after)));
        if (mine !== asked.current) return;
        for (const song of answer.songs) {
          found.set(song.id, song);
          if (!pagesBySong.has(song.id)) pagesBySong.set(song.id, page);
        }
        count = answer.total;
        after = answer.next;
        if (!after) break;
      }
      setSearching(false);
      setResolvedIdentity(JSON.stringify([query, filter, sort]));
      setRows([...found.values()]);
      setTotal(count);
      setNext(after);
      pageCursors.current = cursors;
      pageBySong.current = pagesBySong;
      setFailed(false);
      setPageProblem('');
    } catch (error) {
      if (mine === asked.current) {
        setFailed(true);
        setServerFault(problemKind(error) === 'server');
        setSearching(false);
      }
    }
  }, [url, query, filter, sort]);
  // The server came back after an outage: a library that failed to load tries again by itself,
  // rather than waiting for Try again (2026-11-12 flow walk, server loss).
  useEffect(() => {
    if (!failed) return;
    const back = () => void load();
    window.addEventListener('selecta:back', back);
    return () => window.removeEventListener('selecta:back', back);
  }, [failed, load]);
  const loadNow = useRef(load);
  loadNow.current = load;

  const more = async () => {
    const mine = asked.current;
    const cursor = next;
    if (!cursor || searching) return;
    setPageProblem('');
    try {
      const page = await get<LibraryPage>(url(cursor));
      if (mine !== asked.current) return;
      // The last page removes "Show more songs". If it had focus, hand focus to the first song that
      // just arrived, so a keyboard user carries on from where the new songs start (SF-0226-05).
      const fromMore = !page.next && !!document.activeElement?.closest('.library-more');
      const firstNew = page.songs.find((song) => !pageBySong.current.has(song.id));
      const pageIndex = pageCursors.current.length;
      pageCursors.current = [...pageCursors.current, cursor];
      for (const song of page.songs) {
        if (!pageBySong.current.has(song.id)) pageBySong.current.set(song.id, pageIndex);
      }
      appending.current = true;
      setRows((before) => {
        const known = new Set(before?.map((song) => song.id));
        return [...(before ?? []), ...page.songs.filter((song) => !known.has(song.id))];
      });
      setNext(page.next);
      setTotal(page.total);
      const newPageCount = pagesWanted.current + 1;
      // Already merged the fetched page locally. Do not refetch all earlier pages
      // just because the shareable URL now records this scroll depth.
      pagesJustAppended.current = newPageCount;
      setAddressQuery({ pages: String(newPageCount) });
      if (fromMore && firstNew) {
        window.requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-focus-key="song-details-${firstNew.id}"]`)?.focus());
      }
    } catch {
      // Keep the successful pages and cursor intact so the same page can be retried.
      if (mine === asked.current) setPageProblem('Couldn’t load more songs. The recordings already shown are unchanged.');
      return false; // said here, so the button draws no tick
    }
  };

  // Find the visible row in logarithmic time, not by assuming 100
  // rendered rows per page. Adjacent cursor pages can contain the same ID,
  // and very long song titles can make rows different heights.
  const visiblePage = () => {
    const items = listRef.current?.children;
    if (!items?.length) return 0;
    let low = 0;
    let high = items.length - 1;
    const viewLine = Math.min(window.innerHeight / 3, 240);
    while (low < high) {
      const middle = Math.floor((low + high) / 2);
      const item = items[middle] as HTMLElement;
      if (item.getBoundingClientRect().bottom < viewLine) low = middle + 1;
      else high = middle;
    }
    return Number((items[low] as HTMLElement).dataset.libraryPage ?? '0');
  };

  // Refresh the first two pages and the page the listener is viewing; never
  // poll all 20k rows. Merge by stable ID, even when songs reorder during analysis.
  const refreshShown = useCallback(() => {
    if (searching || rows === null) return Promise.resolve();
    const mine = asked.current;
    const loaded = rows.length;
    const requests = [
      get<LibraryPage>(url(null, Math.min(Math.max(loaded, PAGE_SIZE), MOST_REFRESHED))),
    ];
    const page = visiblePage();
    const deepCursor = page >= 2 ? pageCursors.current[page] : null;
    if (deepCursor) {
      requests.push(get<LibraryPage>(url(deepCursor, PAGE_SIZE)));
    }
    return Promise.all(requests).then((pages) => {
      if (mine !== asked.current) return;
      setFailed(false);
      setTotal(pages[0].total);
      setRows((before) => {
        if (!before) return pages[0].songs;
        const fresh = new Map(pages.flatMap((page) => page.songs).map((song) => [song.id, song]));
        // MI-0162-04: an unchanged song keeps its object, so its memoized row does not re-render, and a
        // refresh that changed nothing keeps the list itself
        let changed = false;
        const merged = before.map((song) => {
          const latestSong = fresh.get(song.id);
          if (!latestSong || JSON.stringify(latestSong) === JSON.stringify(song)) return song;
          changed = true;
          return latestSong;
        });
        return changed ? merged : before;
      });
    }).catch(() => { if (mine === asked.current) setFailed(true); });
  }, [url, rows?.length, searching]);

  useEffect(() => {
    // Deep links and Back/Forward may change only "pages", without changing
    // search or sort. That still must restore the corresponding loaded subset.
    if (pagesJustAppended.current === pagesFrom(pagesAsked)) {
      pagesJustAppended.current = null;
      return;
    }
    pagesJustAppended.current = null;
    pageCursors.current = [null];
    setSearching(true);
    const typedNow = typedSearch.current === query;
    typedSearch.current = null;
    const wait = window.setTimeout(() => void load(), hasEarlyLibrary(url()) || typedNow ? 0 : 0);
    return () => { asked.current += 1; window.clearTimeout(wait); };
  }, [load, pagesAsked]);

  // The active page refreshes during analysis; a hidden tab does no work and
  // catches up as soon as it becomes visible again.
  useVisiblePoll(refreshShown, line.length ? 4000 : 15000);

  useEffect(() => {
    if (typed === query) return;
    const wait = window.setTimeout(() => {
      ownSearchEcho.current = typed;
      typedSearch.current = typed;
      setAddressQuery({ q: typed || null, pages: null });
    }, 200);
    return () => window.clearTimeout(wait);
  }, [typed, query]);

  const holder = useContext(HolderContext);
  const inMix = useMemo(() => new Set(mix.map((item) => item.song_id)), [mix]);
  const add = async (song: LibrarySong, position?: number) => {
    // "play next" means next in what's on screen, so it stops if that's changed
    const guard = position === undefined ? undefined : { 'x-mix-order': orderOf(mix) };
    // ADR-0475 I85: the song lives on another open device; the offer to move there is showing
    const added = await post<MixData>('/mix/songs', { song_id: song.id, position }, guard)
      .catch((error: unknown) => { if (error instanceof ApiError && error.code === 'move_offered') return null; throw error; });
    if (!added) return false;
    setMixData(added);
    notify(position !== undefined ? `${song.title} plays next.` : `Added ${song.title}.`, true);
    return true;
  };
  // I88: chosen songs next on the speaker, in the order shown (each goes in after the last)
  const playSelectedNext = async (chosen: readonly LibrarySong[]) => {
    if (!chosen.length) return;
    setMixData(await post<MixData>('/mix/songs', { song_ids: chosen.map((song) => song.id), position: now.position + 1 }));
    notify(chosen.length === 1 ? `${chosen[0].title} plays next.` : `${chosen.length} songs play next.`, true);
  };
  const never = async (song: LibrarySong) => {
    const nextNever = !song.never;
    // Optimistically update the row in place (0ms), rolling back on error.
    setRows((current) => current?.map((item) => (item.id === song.id ? { ...item, never: nextNever } : item)) ?? null);
    try {
      await post(`/songs/${song.id}/never`);
      notify(song.never ? `${song.title} can play again.` : `${song.title} won’t be picked for mixes.`);
      void load();
    } catch (error) {
      setRows((current) => current?.map((item) => (item.id === song.id ? { ...item, never: song.never } : item)) ?? null);
      throw error;
    }
  };
  const [building, setBuilding] = useState(false);
  const buildingNow = useRef(false);
  const hereNow = useRef(true);
  useEffect(() => {
    hereNow.current = true;
    return () => { hereNow.current = false; };
  }, []);
  const buildOperations = useRef(new Map<string, string>());
  const [confirmStart, setConfirmStart] = useState<{ song: LibrarySong; order: string } | null>(null);
  const startFrom = async (song: LibrarySong, expectedOrder = orderOf(mix)) => {
    // Two different rows can be clicked before React paints the busy state.
    if (buildingNow.current) return;
    buildingNow.current = true;
    setBuilding(true);
    const signature = JSON.stringify([song.id, expectedOrder]);
    const operation = buildOperations.current.get(signature) ?? operationId('build');
    buildOperations.current.set(signature, operation);
    try {
      // no answer frees the rows after the limit; a second press resends the same operation id, and
      // a late answer only brings the current mix up to date, never playback (as in Mixes)
      const data = await answerWithin(post<MixData>(`/vibes/pick/build?start=${song.id}`, undefined, {
        'x-mix-order': expectedOrder,
        'x-operation-id': operation,
      }), 90_000, setMixData);
      buildOperations.current.delete(signature);
      setMixData(data);
      if (hereNow.current) {
        setView('Now');
        void player.playFrom(0);
        notify(`A mix starting from ${song.title}.`, true);
      }
    } catch (error) {
      if (error instanceof ApiError && error.status < 500 && error.code !== 'answer_timeout') buildOperations.current.delete(signature);
      if (error instanceof ApiError && error.code === 'mix_changed') refreshMix();
      if (hereNow.current) notify(errorText(error) || 'Couldn’t build that mix. Try again.');
    } finally {
      buildingNow.current = false;
      setBuilding(false);
    }
  };
  const requestStart = (song: LibrarySong) => {
    // A new mix takes over the current one. Ask consistently with Explore
    // rather than replacing live music directly from a Library row.
    // ADR-0475: with another device playing, a new mix replaces nothing there; that device is asked
    // (I87: on a remote whose speaker has gone, nothing is playing, so nothing is replaced)
    if (mix.length > 0 && now.phase !== 'idle' && !(playOn && !playOn.now) && holder?.speaking !== false) {
      setConfirmStart({ song, order: orderOf(mix) });
      return;
    }
    return startFrom(song);
  };
  // LX-0341-02: an unknown count stays unknown; it never turns into a made-up zero or NaN
  const left = Number.isFinite(status.counts.music) && Number.isFinite(status.counts.analysed)
    ? Math.max(status.counts.music - status.counts.analysed, 0) : 0;
  const analyseAll = async () => {
    await post('/analysis/start');
    refreshStatus();
    notify('Analysing the rest of your library in the background.');
  };
  const analyse = async (song: LibrarySong) => {
    const { ahead, seconds } = await post<{ ahead: number; seconds?: number }>(`/songs/${song.id}/analyse`);
    refreshStatus();
    notify(askedToAnalyse(song.title, ahead, seconds));
  };
  const setPriority = async (song: LibrarySong) => {
    await post(`/songs/${song.id}/priority?priority=${song.priority ? 0 : 100}`);
    if (browser) notify(song.priority ? `${song.title} is measured in turn.` : `${song.title} is measured next on this device.`);
    else notify(song.priority ? `${song.title} moved to background processing.` : `${song.title} moved to the priority list.`);
    await load();
  };
  // A recording link may refer to an ID outside the current filtered or paginated rows.
  // Resolve that exact ID separately: never substitute a same-title recording.
  const songAsked = useQueryParam('song');
  const songWanted = songAsked && /^\d+$/.test(songAsked) && Number.isSafeInteger(Number(songAsked)) && Number(songAsked) > 0
    ? Number(songAsked) : null;
  const [linkedSong, setLinkedSong] = useState<LibrarySong | null>(null);
  const [linkProblem, setLinkProblem] = useState<'missing' | 'unavailable' | null>(null);
  const [linkRetry, setLinkRetry] = useState(0);
  const openedFromAddress = useRef<number | null>(null);
  useEffect(() => {
    // Back/Forward must not leave the previously linked recording open.
    const previous = openedFromAddress.current;
    if (previous !== null && previous !== songWanted) {
      setOpened((current) => current === previous ? null : current);
    }
    openedFromAddress.current = songWanted;
    let live = true;
    setLinkedSong(null);
    setLinkProblem(null);
    if (songWanted === null || committedRows === null) return;
    if (committedRows.some((song) => song.id === songWanted)) {
      setOpened(songWanted);
      return;
    }
    // Numeric search ranks an exact recording ID ahead of titles or artists.
    // The API's normal all-music view also bypasses a stale UI filter.
    void get<LibraryPage>(`/library?q=${songWanted}&state=all&limit=1`)
      .then((page) => {
        if (!live) return;
        const exact = page.songs.find((song) => song.id === songWanted);
        if (exact) {
          setLinkedSong(exact);
          setOpened(songWanted);
        } else setLinkProblem('missing');
      })
      .catch(() => { if (live) setLinkProblem('unavailable'); });
    return () => { live = false; };
    // A refreshed row list does not need to refetch the same deep link.
  }, [songWanted, searchIdentity, resolvedIdentity, linkRetry]);
  const lookedUpMissing = useRef<number | null>(null);
  // LX-0349-05: a change made in the open sheet can move its song out of the current view (This is
  // music, from Set aside). The sheet stays open on that same recording, read afresh by its ID, so
  // the way back (Let Selecta decide) is still right there.
  const missingOpenSong = opened !== null && rows !== null && !rows.some((song) => song.id === opened);
  useEffect(() => {
    if (opened === null || !missingOpenSong) {
      lookedUpMissing.current = null;
      return;
    }
    if (linkedSong?.id === opened || lookedUpMissing.current === opened) return;
    // Refreshing unrelated rows must not restart or cancel this exact-ID lookup.
    lookedUpMissing.current = opened;
    let live = true;
    void get<LibraryPage>(`/library?q=${opened}&state=all&limit=1`)
      .then((page) => {
        const exact = page.songs.find((song) => song.id === opened);
        if (live && exact) setLinkedSong(exact);
      })
      .catch(() => undefined); // a linked song that cannot be found is simply not opened
    return () => { live = false; };
  }, [opened, missingOpenSong, linkedSong?.id]);
  const lastShown = useRef<LibrarySong | null>(null);
  const shownDetails = rows?.find((song) => song.id === opened)
    ?? (linkedSong?.id === opened ? linkedSong : null)
    // while that fresh read is on its way, the sheet keeps what it last showed rather than vanishing
    ?? (lastShown.current?.id === opened ? lastShown.current : null);
  lastShown.current = shownDetails;
  const closeDetails = () => {
    setOpened(null);
    setLinkedSong(null);
    if (songAsked !== null) setAddressQuery({ song: null });
  };
  // One pass rather than comparing every row against every other row: long
  // libraries can reach 20,000 songs, and identical titles must still select
  // the correct ID without a quadratic render or name collisions.
  const duplicateIds = useMemo(() => {
    const firstByName = new Map<string, number>();
    const duplicates = new Set<number>();
    for (const song of rows ?? []) {
      const identity = JSON.stringify([song.title, song.artist]);
      const first = firstByName.get(identity);
      if (first !== undefined) {
        duplicates.add(first);
        duplicates.add(song.id);
      } else firstByName.set(identity, song.id);
    }
    return duplicates;
  }, [rows]);
  // LX-0340-05: a title shared by different artists names the artist in every button, so no two
  // buttons for different recordings ever read the same to a screen reader
  const sharedTitles = useMemo(() => {
    const seen = new Set<string>();
    const shared = new Set<string>();
    for (const song of rows ?? []) {
      const title = song.title ?? 'Untitled';
      if (seen.has(title)) shared.add(title);
      seen.add(title);
    }
    return shared;
  }, [rows]);
  // MI-0162-04: rows get one stable set of actions that always run the newest handlers, and plain facts,
  // so a status, mix or jobs poll re-renders only the rows whose own facts changed.
  const [rowRemove, setRowRemove] = useState<{ kind: 'cloud' | 'unbacked'; song: LibrarySong } | null>(null);
  const latest = useRef({ toggleBatch, requestStart, analyse, add, setPriority, never, songAsked, now });
  latest.current = { toggleBatch, requestStart, analyse, add, setPriority, never, songAsked, now };
  const rowActions = useMemo<LibraryRowActions>(() => ({
    toggle: (id, range) => latest.current.toggleBatch(id, range),
    open: (id) => {
      if (latest.current.songAsked !== null) setAddressQuery({ song: null });
      // the row's cover and title travel into the sheet when page transitions run
      openFromRow(id, () => setOpened(id));
    },
    start: (song) => latest.current.requestStart(song),
    analyse: (song) => latest.current.analyse(song),
    add: (song, playNext) => latest.current.add(song, playNext ? latest.current.now.position + 1 : undefined),
    priority: (song) => latest.current.setPriority(song),
    never: (song) => latest.current.never(song),
    removeCloud: (song) => setRowRemove({ kind: 'cloud', song }),
    removeUnbacked: (song) => setRowRemove({ kind: 'unbacked', song }),
  }), []);
  const linePlaces = useMemo(() => {
    const places = new Map<number, number>();
    line.forEach((id, place) => { if (!places.has(id)) places.set(id, place); });
    return places;
  }, [status.analysing]);
  const { counts } = status;
  const compact = preferences.density === 'compact';
  const on = useFlags();
  const cardLayout = preferences.libraryLayout === 'cards' && on('library.card_view');
  // a browser that measures songs itself can measure one first (deviceMusicLibrary.ts)
  const measuresFirst = (song: LibrarySong) => !!browser && flagListed('cloud.browser_harmonic') && song.detected_bpm === null && song.availability === 'here';
  // batch actions need at least one thing they can do
  const batch = on('library.batch') && (on('library.priority') || on('library.never_play'));
  const [selectMode, setSelectMode] = useState(false);
  const selecting = selectMode || visibleSelected.length > 0;
  // List and cards trade places by gliding the rows on screen; with motion off it just changes
  const changeLayout = (layout: 'list' | 'cards') => void flip(visibleRows(listRef.current, ':scope > li'), () => flushSync(() => setPrefs({ libraryLayout: layout })));
  // cloud.one_shell: with no music on this account's devices, no place chip names this device
  const hasNone = (status.places?.none ?? 0) > 0;
  const chipsFor = (now: NonNullable<typeof placed>) => placeChips(now, places?.otherDevices ?? false, hasNone, favouritesShown).filter((chip) => !browser?.cloudOnly || chip.name !== 'here');

  return (
    <main className={`page library density${browser ? ' library-browser' : ''}`} id="main" data-select-mode={selecting ? 'on' : undefined}>
      {browser && (
        <BrowserLibraryHead songs={counts.music} playable={counts.ready} setAside={counts.set_aside} action={browser.action}
          places={places ? status.places : undefined} cloudOnly={browser.cloudOnly}
          onNowhere={() => setAddressQuery({ show: 'none', aside: null, pages: null }, { push: true })}
          onSetAside={() => setAddressQuery({ show: 'set_aside', aside: null, pages: null }, { push: true })} />
      )}
      {!browser && <header className="library-head">
        <div className="library-head-line">
        <h1 className="display small">Library</h1>
        <p className="library-summary">
          <Counter value={counts.ready} words="ready for mixes" />
          {analysisAvailable && <Counter value={counts.analysed} words="analysed" />}
          <Counter value={counts.music} words="songs" />
          {/* LX-0341-07: an attention count opens exactly the songs it counts */}
          {!!counts.set_aside && Number.isFinite(counts.set_aside) && (
            <button type="button" className="link library-summary-link"
              onClick={() => setAddressQuery({ show: 'set_aside', pages: null }, { push: true })}>
              <b>{counts.set_aside.toLocaleString()}</b> set aside
            </button>
          )}
        </p>
        </div>
        <p className="library-readiness-help">{words().libraryReadyMeaning}</p>
      </header>}
      {lead}
      {/* lucy.page_hooks: the songs selected here, for Lucy and her Ask Lucy buttons */}
      <LucyPageHooks context={{ surface: 'library', label: selectedIds.length ? `Library: ${selectedIds.length} selected` : 'Library', ...(selectedIds.length ? { selectedSongIds: selectedIds.slice(0, 200) } : {}) }} />
      {browser && (
        <BrowserLibraryToolbar typed={typed} onTyped={setTyped}
          filters={placed ? chipsFor(placed) : shownFilters.filter((option) => analysisAvailable || !option.measures).map((option) => ({ name: option.name, label: option.name === 'all' ? 'All' : option.name === 'ready' ? (browser.cloudOnly ? 'Plays here' : 'On this device') : option.label }))}
          pressed={placed ? (name) => chipsFor(placed).some((chip) => chip.name === name && chip.pressed) : undefined}
          filter={filter} onFilter={(name) => setAddressQuery(placed ? { ...pressPlace(placed, name), pages: null } : { show: name === 'all' ? null : name, pages: null }, { push: true })}
          sorts={placed ? placeSorts(shownSorts().filter((option) => option.name !== 'tempo'), placed) : shownSorts().filter((option) => analysisAvailable || option.name !== 'tempo')} sort={sort}
          onSort={(name) => setAddressQuery({ sort: name === 'title' ? null : name, pages: null }, { push: true })}
          cards={cardLayout} onCards={(cards) => changeLayout(cards ? 'cards' : 'list')} cardsOffered={on('library.card_view')} />
      )}
      {!browser && <><div className="library-find">
        <SearchField label="Search your library" value={typed} onChange={setTyped} placeholder="Search titles, artists, remixes, credits or recording ID" />
        <label className="library-sort">
          Sort by
          <select value={sort} onChange={(event) => setAddressQuery({ sort: event.target.value === 'title' ? null : event.target.value, pages: null }, { push: true })}>
            {shownSorts().map((option) => <option key={option.name} value={option.name}>{option.label}</option>)}
          </select>
        </label>
        <div className="row library-density" role="group" aria-label="Row size">
          <button aria-pressed={!compact} onClick={() => chooseDensity('comfortable')}>Comfortable</button>
          <button aria-pressed={compact} onClick={() => chooseDensity('compact')}>Compact</button>
        </div>
        {on('library.card_view') && (
          <div className="row library-layout" role="group" aria-label="Library layout">
            <button type="button" aria-pressed={!cardLayout} onClick={() => changeLayout('list')}>List view</button>
            <button type="button" aria-pressed={cardLayout} onClick={() => changeLayout('cards')}>Card view</button>
          </div>
        )}
      </div>
      <div className="chips library-filters" role="group" aria-label="Filter Library recordings" ref={filterStrip}>
        {shownFilters.filter((option) => (analysisAvailable || !option.measures) && !option.browserOnly).map((option) => (
          <button key={option.name} aria-pressed={filter === option.name} onClick={() => setAddressQuery({ show: option.name === 'all' ? null : option.name, pages: null }, { push: true })}>
            {option.label}
          </button>
        ))}
        {(filter !== 'all' || query) && <button type="button" className="quiet" onClick={() => { setTyped(''); setAddressQuery({ q: null, show: null, pages: null }, { push: true }); }}>Clear all filters</button>}
        <span className={INDICATOR_CLASS} aria-hidden="true" />
      </div></>}
      {filter === 'not_yet' && left > 0 && (
        <div className="row wrap analyse-all">
          <span className="hint">
            {countOf(left, 'song')} left. {analysisWords(status.eta?.analysis)}
          </span>
          {status.analysis_running ? (
            <button onClick={() => setView('Workshop')}>Analysing now, see progress</button>
          ) : (
            <Action run={analyseAll}>Analyse them all</Action>
          )}
        </div>
      )}
      {/* LX-0342-01: the count comes straight after the filters, ahead of the selection tools, so on a
          phone it is still on screen beside the search that changed it */}
      {/* The status stays mounted while a new search or filter loads, so a screen reader hears the new
          count: a live region that is removed and added again is never announced (NVDA, 2026-11-12). */}
      {browser && (
        <BrowserLibraryMeta
          countWords={committedRows === null ? '' : <RollingCount value={total} format={(all) => countWords(committedRows.length, all, true)} />}
          updating={searching} selected={visibleSelected.length} selectRef={selectionEntryRef}
          canSelect={(batch || !!places) && !!committedRows?.length && !asideView}
          selectMode={selectMode}
          onToggleSelectMode={() => {
            if (selecting) {
              setSelectMode(false);
              setBatchSelection({ identity: selectionIdentity, ids: [] });
            } else {
              setSelectMode(true);
            }
          }}
          onSelectAll={() => {
            if (!committedRows || searching || failed) return;
            setSelectMode(true);
            setBatchSelection({ identity: selectionIdentity, ids: committedRows.slice(0, 200).map((song) => song.id) });
            cascadeTicks(listRef.current);
          }}
          onClear={() => { setSelectMode(false); setBatchSelection({ identity: selectionIdentity, ids: [] }); selectionEntryRef.current?.focus(); }}>
          {holder?.speaking && now.phase !== 'idle' && <RemoteSelection songs={visibleSelected} holder={holder} disabled={searching || failed} playNext={playSelectedNext} />}
          {on('library.never_play') && (
            <>
              <button type="button" disabled={searching || failed} onClick={() => askBatch('never')}>Never play</button>
              <button type="button" disabled={searching || failed} onClick={() => askBatch('allow')}>Allow in mixes</button>
            </>
          )}
          {on('library.priority') && analysisAvailable && (
            <>
              <button type="button" disabled={searching || failed} onClick={() => askBatch('prioritize')}>Prioritize</button>
              <button type="button" disabled={searching || failed} onClick={() => askBatch('deprioritize')}>Remove priority</button>
            </>
          )}
          {/* library.places: the selection's copies leave the cloud library; files on devices stay */}
          {places && <RemoveFromCloud songs={visibleSelected} chrome={places} disabled={searching || failed} onDone={async (_answer, words) => {
            setBatchSelection({ identity: selectionIdentity, ids: [] });
            notify(words);
            refreshStatus();
            await load();
          }} />}
          {places && <RemoveFromLibrary songs={visibleSelected} chrome={places} disabled={searching || failed} onDone={async (_answer, words) => {
            setBatchSelection({ identity: selectionIdentity, ids: [] });
            notify(words);
            refreshStatus();
            await load();
          }} />}
          {/* cloud.move_to_cloud: the selection's songs on this device upload to the cloud library */}
          {places?.uploadSongs?.(visibleSelected, 'selected')}
        </BrowserLibraryMeta>
      )}
      {placed?.place === 'here' && !placed.aside && !!committedRows?.length && places?.uploadSongs?.(committedRows, 'shown')}
      {placed?.place === 'none' && !placed.aside && !!committedRows?.length && places && committedRows.some(isKeptNowhere) && (
        <div className="banner" data-tone="warn" role="status" data-testid="library-none-cleanup">
          <p>These songs have no audio copy in your cloud library or on any of your devices.</p>
          <RemoveFromLibrary
            songs={committedRows}
            chrome={places}
            disabled={searching || failed}
            label={`Remove all ${committedRows.filter(isKeptNowhere).length} shown from library`}
            onDone={async (_answer, words) => {
              setBatchSelection({ identity: selectionIdentity, ids: [] });
              notify(words);
              refreshStatus();
              await load();
            }}
          />
        </div>
      )}
      {!browser && <p className="hint library-count" role="status">{committedRows === null ? '' : <RollingCount value={total} format={(all) => `${countWords(committedRows.length, all, false)}.`} />}</p>}
      {!browser && batch && committedRows !== null && committedRows.length > 0 && filter !== 'set_aside' && (
        <section className="library-batch" aria-label="Select Library recordings">
          <div className="row wrap">
            <button ref={selectionEntryRef} disabled={searching || failed} onClick={() => {
              setBatchSelection({ identity: selectionIdentity, ids: committedRows.slice(0, 200).map((song) => song.id) });
              cascadeTicks(listRef.current);
            }}>Select up to 200 loaded songs</button>
            {visibleSelected.length === 0 && <span className="hint">Or use the checkboxes beside recordings to select them individually. Shift selects a range.</span>}
          </div>
          {visibleSelected.length > 0 && (
            <div className="library-batch-actions" aria-label="Actions for selected loaded recordings" data-arrive="">
              <p className="hint" role="status"><RollingCount value={visibleSelected.length} format={String} /> of {committedRows.length} loaded recordings selected (limit 200). Search, filter or sort changes clear selection; batch changes never move or delete audio.</p>
              <div className="row wrap">
                <button onClick={() => {
                  setBatchSelection({ identity: selectionIdentity, ids: [] });
                  selectionEntryRef.current?.focus();
                }}>Clear selection</button>
                {on('library.priority') && (
                  <>
                    <button disabled={searching || failed} onClick={() => askBatch('prioritize')}>Prioritize selected</button>
                    <button disabled={searching || failed} onClick={() => askBatch('deprioritize')}>Remove priority</button>
                  </>
                )}
                {on('library.never_play') && (
                  <>
                    <button disabled={searching || failed} onClick={() => askBatch('never')}>Never play selected</button>
                    <button disabled={searching || failed} onClick={() => askBatch('allow')}>Allow selected</button>
                  </>
                )}
              </div>
            </div>
          )}
        </section>
      )}
      {!browser && searching && committedRows !== null && <p className="hint" role="status">Updating results…</p>}
      {failed && committedRows === null && <Problem retry={load}><span>Couldn’t load your library. Your songs are fine.</span>{serverFault && <span className="library-fault"> Something went wrong inside SelectaDJ, not your connection.</span>}</Problem>}
      {failed && committedRows !== null && <div className="row wrap" role="status"><span className="warn">Can’t check on your library right now, so what’s shown may be out of date.</span><Action working="Retrying…" run={load}>Retry loading</Action></div>}
      {committedRows === null && !failed && <Skeleton variant={cardLayout ? 'cards' : 'library'} lines={6} label="Loading your songs" retry={() => void load()} />}
      {browser && committedRows?.length === 0 && !failed && (
        <BrowserLibraryEmpty query={query} filterLabel={placed ? placeLabel(placed) : filter === 'all' ? null : filter === 'ready' ? 'On this device' : FILTERS.find((option) => option.name === filter)?.label ?? filter}
          onClearSearch={() => { setTyped(''); setAddressQuery({ q: null, pages: null }); }}
          onShowAll={() => setAddressQuery({ show: null, pages: null }, { push: true })} />
      )}
      {!browser && committedRows?.length === 0 && !failed && (
        <section className="empty-state" data-glow="">
          <h2>{query ? `Nothing matches “${query}”.` : counts.music === 0 && filter === 'all' ? 'Your library is empty' : filter === 'ready' ? 'No songs are ready for mixes yet' : 'No songs in this view'}</h2>
          <p>{counts.music === 0 && !query && filter === 'all' ? 'Add a folder of your music to begin. The original audio stays in place while SelectaDJ scans and analyses it.' : filter === 'ready' && !query ? 'A song becomes ready for mixes once SelectaDJ has analysed it. Show all songs to see how far each one has got.' : !query && filter !== 'all' ? `No song is in ${FILTERS.find((option) => option.name === filter)?.label ?? filter} right now. Show all songs to see the rest of your library.` : 'Try a different title, artist, recording ID or spelling, or show all songs to check their progress. Approximate matches must be checked before selecting a recording.'}</p>
          {/* WP3 pilot: set-aside songs never appear under Everything, so a search there can miss them */}
          {query && filter !== 'set_aside' && counts.set_aside > 0 && (
            <p className="hint">Set-aside songs are only searched under Set aside.</p>
          )}
          {/* LX-0343-07: say which constraints are hiding songs, so clearing them is a known step */}
          {(query || filter !== 'all') && (
            <p className="hint library-active-constraints">
              Looking in: {FILTERS.find((option) => option.name === filter)?.label ?? filter}{query ? `, searching for “${query}”` : ''}.
            </p>
          )}
          <div className="row wrap">
            {counts.music === 0 && !query && filter === 'all' && <button onClick={() => setView('Workshop')}>Add music</button>}
            {query && <button onClick={() => { setTyped(''); setAddressQuery({ q: null, pages: null }); }}>Clear search</button>}
            {filter !== 'all' && <button onClick={() => setAddressQuery({ show: null, pages: null }, { push: true })}>Show all songs</button>}
          </div>
        </section>
      )}
      {!!committedRows?.length && !cardLayout && (
        <div className="library-column-head" aria-hidden="true">
          <span>{browser ? 'Song' : 'Song and artist'}</span>
          <span>{analysisAvailable || committedRows.some((one) => one.bpm !== null) ? 'Tempo · Key · Length' : 'Length'}</span>
          <span>{places ? 'Where it is kept' : browser ? 'Plays here' : 'Mix readiness'}</span>
          <span>{browser ? '' : 'Actions'}</span>
        </div>
      )}
      {/* library.row_preview: local mode plays the song's own file through the API; Cloud passes a device file reader */}
      <RowPreviewProvider source={browser ? browser.preview ?? null : localPreview}>
      <ul ref={listRef} className={`rows library-rows ${cardLayout ? 'library-cards' : ''}`} aria-busy={searching}>
        {committedRows?.map((song) => (
          <LibraryRow key={song.id} song={song} page={pageBySong.current.get(song.id) ?? 0} actions={rowActions}
            selectable={(batch || !!places) && !asideView} selected={selectedIdSet.has(song.id)}
            selectionFull={selectedIdSet.size >= 200} searching={searching} failed={failed} building={building}
            duplicate={duplicateIds.has(song.id)} sharedTitle={sharedTitles.has(song.title ?? 'Untitled')}
            inMix={inMix.has(song.id)} searched={!!query} playing={now.phase !== 'idle'}
            current={now.phase !== 'idle' && mix[now.position]?.song_id === song.id}
            linePlace={linePlaces.get(song.id) ?? -1} eta={status.eta?.line[song.id]}
            lyricsFlag={on('lyrics.lookup')} priorityFlag={on('library.priority') && (analysisAvailable || measuresFirst(song))} neverFlag={on('library.never_play')} measured={analysisAvailable || song.bpm !== null} browser={!!browser}
            art={on('library.art_embedded')} mark={marking && query ? query : ''} />
        ))}
      </ul>
      </RowPreviewProvider>
      {pageProblem && <p role="alert" className="warn">{pageProblem}</p>}
      {next && <Action className="library-more" disabled={searching} working="Loading…" run={more}>{pageProblem ? 'Retry showing more songs' : 'Show more songs'}</Action>}
      {songAsked !== null && songWanted === null && (
        <p role="status" className="hint">That recording link is invalid. <button type="button" onClick={closeDetails}>Dismiss</button></p>
      )}
      {songWanted !== null && linkProblem && (
        <p role="status" className="hint">
          {linkProblem === 'missing' ? 'That exact recording is no longer available in your Library.' : 'Couldn’t open that recording. Check your connection to SelectaDJ.'}
          {' '}<button type="button" onClick={() => setLinkRetry((attempt) => attempt + 1)}>Try again</button>
          {' '}<button type="button" onClick={closeDetails}>Dismiss</button>
        </p>
      )}
      {tail}
      {places?.exports}
      {shownDetails && <SongDetails key={shownDetails.id} song={shownDetails} onClose={closeDetails} onChanged={() => { refreshStatus(); void load(); }} notify={notify} onPriority={setPriority} onNever={never} measured={analysisAvailable || shownDetails.bpm !== null} analysedHere={analysisAvailable}
        onPlayNext={holder?.speaking && now.phase !== 'idle' ? (song) => add(song, now.position + 1) : undefined} />}
      {rowRemove && places && (rowRemove.kind === 'cloud' ? (
        <RemoveFromCloudDialog songs={[rowRemove.song]} chrome={places} onClose={() => setRowRemove(null)} onDone={async (_answer, words) => {
          notify(words);
          refreshStatus();
          await load();
        }} />
      ) : (
        <RemoveFromLibraryDialog songs={[rowRemove.song]} chrome={places} onClose={() => setRowRemove(null)} onDone={async (_answer, words) => {
          notify(words);
          refreshStatus();
          await load();
        }} />
      ))}
      {confirmBatch && <Dialog title={batchWords(confirmBatch.action, confirmBatch.songs.length).title} onClose={() => setConfirmBatch(null)}
        footer={<>
          <button onClick={() => setConfirmBatch(null)}>Cancel</button>
          <Action className="primary" working="Saving…" run={applyBatch}>{batchWords(confirmBatch.action, confirmBatch.songs.length).confirm}</Action>
        </>}>
        <p>{batchWords(confirmBatch.action, confirmBatch.songs.length).body}</p>
        <ul className="batch-preview">{batchLines(confirmBatch.songs.slice(0, 15)).map(({ id, line }) => <li key={id}>{line}</li>)}</ul>
        {confirmBatch.songs.length > 15 && <p>…and {confirmBatch.songs.length - 15} more.</p>}
      </Dialog>}
      {confirmStart && (
        <Dialog
          title="Replace your current mix?"
          onClose={() => setConfirmStart(null)}
          footer={(
            <>
              <button onClick={() => setConfirmStart(null)}>Keep current mix</button>
              <Action className="primary" limit={0} working="Building…" run={async () => {
                const selected = confirmStart;
                setConfirmStart(null);
                await startFrom(selected.song, selected.order);
              }}>Replace and play</Action>
            </>
          )}
        >
          <p>Starting a mix from <b>{confirmStart.song.title ?? 'this song'}</b> replaces your current mix. What is playing now will stop when the new mix starts.</p>
          <p className="hint">Your saved drafts are not affected. Cancel to keep listening.</p>
        </Dialog>
      )}
    </main>
  );
}
