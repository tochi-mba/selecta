import { Suspense, type ComponentProps, type ReactNode } from 'react';
import { lazyPage as lazy } from '../ui/staleBuild';
import type { MixData, Request, Status } from '../api';
import type { FlagId } from '../flags';
import type { MediaResolver, MediaStore, SourceBook } from '../media';
import type { NowState } from '../player';
import { describeRoute, destinationOf, DESTINATIONS, type MoreDestination, type MoreDestinationId, type ShellRoute } from '../shell/manifest';
import { Skeleton } from '../ui/Skeleton';
import { Mixes } from '../views/Mixes';
import { Now } from '../views/Now';
import { CurrentMix } from '../views/CurrentMix';
import { LucyCloudSettings } from '../views/LucyCloudSettings';
import type { ViewProps } from '../views/shared';
import { RemoteListen } from '../devices/RemoteListen';
import { ControllerListen } from '../devices/ControllerListen';
import type { useHoldings } from '../devices/useHoldings';
import type { usePlayOn } from '../devices/playOn';
import type { useRemote } from '../devices/useRemote';
import type { useWhereToPlay } from '../devices/useWhereToPlay';
import { NOTHING_PLAYABLE_NOTICE } from '../engine/scheduler';
import { runningTime } from '../lib';
import type { Api } from './api';
import { CloudLibrary } from './CloudLibrary';
import type { CloudStorageFacts } from './cloudStorageFacts';
import { UploadEverything } from './uploadEntry';
import { CannotPlayHere, ListenEmpty, MixesEmpty, NotOnThisAccount, OnlyOnYourComputer, PageNotFound } from './DeviceMusicEmpty';
import { MeasuringFindings } from './MeasuringFindings';
import type { useLocalFirstPlayer } from './deviceMusicPlayer';
import { BROWSER_MIX_NEEDS } from './deviceMusicMixes';
import { EMPTY_MIX, type mediaRequest } from './deviceMusicRequest';
import { MixProblem, StatusProblem, ThisDevice } from './deviceMusicParts';
import { StemsCard } from './stems/StemsCard';
import type { useStemsEngine } from './stems/useStemsEngine';
import type { RecipeStore } from './recipeStore';
import { SavedBrowserMixes } from './SavedBrowserMixes';
import { SoundCheck } from './SoundCheck';
import { QueueSources } from './QueueSources';
import { ListenQueue } from './ListenQueue';
import { onboardingFinished } from './onboarding/state';
import type { useImportShellView } from './importSession';
import { oneShellOpen } from './musicHomes';
import { deviceSongs } from './libraryPlaces';
import { navigate } from '../router';
import { CloudSongsAnalysis } from './CloudSongsAnalysis';
import { CloudOnlyLibrary } from './CloudOnlyLibrary';
import { ExportElsewhere } from '../views/exportElsewhere';
import { cloudFileOn } from './cloudFileExport';
import { CloudFileOffer } from './CloudFileOffer';
import { TransitionsGettingReady } from './TransitionsGettingReady';
import { accountMixesOn } from './accountMixes';
import { AccountDraftEditor, accountDraftActions } from './AccountDrafts';
import { Links, Mix, MyMixes } from '../routeChunks';

// Heavy Cloud routes load on demand. The editor, My Mixes and Discover are local mode's own split
// pages (routeChunks.ts), so a page transition waits on their code as it does there.
const Lucy = lazy(() => import('../views/Lucy'));
const ListeningRoom = lazy(() => import('../listening-room/ListeningRoom')); // tools.listening_room
const CloudWorkspace = lazy(() => import('./CloudWorkspace').then((m) => ({ default: m.CloudWorkspace })));
const BrowserHarmonicMatches = lazy(() => import('./BrowserHarmonicMatches').then((m) => ({ default: m.BrowserHarmonicMatches })));
const OnboardingSpine = lazy(() => import('./onboarding/OnboardingSpine').then((m) => ({ default: m.OnboardingSpine })));

type Player = ReturnType<typeof useLocalFirstPlayer>;

/** Everything CloudShell knows that its pages draw from, handed over in one object. */
export type CloudShellPagesContext = {
  api: Api;
  cloud: Request;
  request: Request;
  media: ReturnType<typeof mediaRequest>;
  workspaceId: string;
  on: (id: FlagId) => boolean;
  route: ShellRoute;
  moreItems: MoreDestination[];
  /** Places More leaves out that their address still opens (`lockedMoreDestinations`) */
  lockedPlaces: MoreDestination[];
  more: (id: MoreDestinationId) => ReactNode;
  shared: ViewProps | null;
  status: Status | null;
  statusProblem: string;
  setStatusProblem: (words: string) => void;
  refreshStatus: () => void;
  refreshMix: () => void;
  data: MixData;
  mixProblem: boolean;
  setMixData: (next: MixData) => void;
  shellPlayer: Player['player'];
  now: NowState;
  playback: Player['device'];
  refusal: Player['refusal'];
  output: Player['output'];
  notify: ViewProps['notify'];
  openStore: () => Promise<MediaStore>;
  connect: ReactNode;
  sweepLapsed: (force?: boolean) => Promise<void>;
  stems: ReturnType<typeof useStemsEngine>;
  recipes: RecipeStore;
  deviceTrack: MediaResolver;
  /** Any song, from this device first and then the cloud library: a chord match is heard from it. */
  resolveTrack?: MediaResolver;
  book: SourceBook;
  lucyHere: boolean;
  offlineShell: boolean;
  browserHarmonic: boolean;
  workspacePage: boolean;
  coexisting: boolean;
  newMember: boolean;
  spineDeps: ComponentProps<typeof OnboardingSpine>['deps'];
  setSpine: (open: boolean) => void;
  setSpineAsked: (asked: boolean) => void;
  savedMixes: number | null;
  fileCheck: { running: boolean; at: number | null };
  connected: number;
  mixReady: number;
  localExport: ReactNode;
  importLive: ReturnType<typeof useImportShellView>;
  remote: ReturnType<typeof useRemote>;
  playWays: ComponentProps<typeof RemoteListen>['ways'];
  holdings: ReturnType<typeof useHoldings>;
  where: ReturnType<typeof useWhereToPlay>;
  followsHere: boolean;
  newest: { mix_id: string; name: string; songs: number; ids?: number[] } | null;
  songOrder: number[];
  playOn: ReturnType<typeof usePlayOn>;
  /** cloud.one_shell: false with no music on this account's devices (the cloud-only profile) */
  devicesHere: boolean;
  /** library.places: this account's Cloud storage, for Workspace; null without Cloud storage */
  cloudStorage: CloudStorageFacts | null;
  /** devices.speaker_picker: the line on Listen that says where the music plays; null when off */
  speakerLine?: ReactNode;
  /** This account can upload now (Cloud storage on). Not `coexisting`: an account switched to On
   * this device still keeps its uploaded songs, and they play, but every upload is refused, so
   * nothing offers one (T-20261129-5d34). */
  canUploadNow?: boolean;
};

/** The page CloudShell shows for its route. Moved out of CloudShell.tsx unchanged, so the shell
 * stays under the file-length cap; every branch draws what it drew there. */
export function CloudShellPages({ at }: { at: CloudShellPagesContext }): ReactNode {
  const { api, cloud, request, media, workspaceId, on, route, moreItems, lockedPlaces, more, shared, status, statusProblem, setStatusProblem, refreshStatus, refreshMix } = at;
  const { data, mixProblem, setMixData, shellPlayer, now, playback, refusal, output, notify, openStore, connect, sweepLapsed, stems, recipes, deviceTrack, book } = at;
  const { lucyHere, offlineShell, browserHarmonic, workspacePage, coexisting, newMember, spineDeps, setSpine, setSpineAsked, savedMixes, fileCheck, connected, mixReady, localExport, importLive } = at;
  const { remote, playWays, holdings, where, followsHere, newest, songOrder, playOn } = at;
  // music on this device unless the shell says there is none (cloud.one_shell, cloud only)
  const devicesHere = at.devicesHere !== false;
  // cloud.one_shell, cloud only: songs come from Upload music, never a folder on this device
  const uploadPlace = devicesHere ? null : moreItems.find((place) => place.id === 'uploads')?.path ?? null;
  const cloudOnly = devicesHere ? undefined : { upload: uploadPlace };
  const cloudFile = coexisting && cloudFileOn();
  // cloud.one_shell: where the cloud studio is with the uploaded songs, which the older card said
  const uploadsPlace = moreItems?.find((place) => place.id === 'uploads') ?? null;
  // library.places, music on this device and a cloud library: how many songs kept on devices
  // still need choosing here, and where this account uploads (empty states, getting started)
  const kept = devicesHere && on('library.places') && status ? deviceSongs(status) : null;
  const canUploadTo = devicesHere && on('library.places') && coexisting ? uploadsPlace?.path ?? null : null;
  const bothPlaces = kept ? { toChoose: Math.max(0, kept.wanted - kept.here), upload: canUploadTo } : undefined;
  const cloudAnalysis = oneShellOpen() && coexisting && on('cloud.hosted_render') ? <CloudSongsAnalysis api={api} workspaceId={workspaceId} upload={uploadsPlace && { path: uploadsPlace.path, label: uploadsPlace.label }} /> : null;
  // cloud.account_mixes: My Mixes lists the account's drafts and the editor opens one (AccountDrafts.tsx)
  const drafts = accountMixesOn() ? accountDraftActions({ request, setMixData, refreshStatus, player: shellPlayer, notify }) : null;
  // ADR-0476: Lucy reads the account's API herself, so she opens at once, never behind the
  // catalogue's first load (2,919 songs took about 30 s on staging)
  if (route.page === 'lucy' && lucyHere) {
    return (
      <Suspense fallback={<main className="page" id="main" aria-busy="true"><h1 className="display small">Lucy</h1><Skeleton variant="rows" lines={4} label="Opening Lucy" /></main>}>
        <Lucy conversation={route.conversation} setMixData={setMixData} player={shellPlayer} request={request} usageRequest={cloud} settingsPanel={<LucyCloudSettings request={cloud} />} />
      </Suspense>
    );
  }
  if (route.page === 'more') {
    const item = moreItems.find((place) => place.id === route.id) ?? lockedPlaces.find((place) => place.id === route.id);
    if (!item) return <NotOnThisAccount />;
    if (item.id === 'workspace') return <ThisDevice openStore={openStore}>{connect}<StemsCard enabled={stems.enabled} store={stems.store} /></ThisDevice>;
    if (item.id === 'listening_room') {
      return (
        <Suspense fallback={<main className="page" id="main" aria-busy="true"><h1 className="display small">Listening Room</h1><Skeleton variant="pairs" lines={2} label="Opening the Listening Room" /></main>}>
          <ListeningRoom workspaceId={workspaceId} mix={data.mix} mixName={data.name} mixId={recipes.current() ?? null} loading={data === EMPTY_MIX && !mixProblem} resolve={deviceTrack} shellPlaying={now.phase === 'playing' && (playback.view?.speaker === 'here' || !on('devices.remote_control'))} pauseShell={() => shellPlayer.togglePause()} />
        </Suspense>
      );
    }
    return <main className="page" id="main" data-place={item.id}><h1 className="display small">{item.label}</h1><div className="stack">{more(item.id)}</div></main>;
  }
  if (!shared) {
    const bootVariant = route.page === 'edit' ? 'timeline'
      : route.page === 'mixes' ? (route.tab === 'browse' ? 'vibes' : 'cards')
        : route.page === 'library' ? 'library'
          : route.page === 'listen' ? 'listen'
            : route.page === 'discover' ? 'pairs'
              : 'rows';
    return <main className="page" id="main" aria-busy={!statusProblem}><h1 className="display small">{describeRoute(route).title}</h1>{statusProblem ? (offlineShell ? <StatusProblem words={statusProblem} onRetry={() => { setStatusProblem(''); refreshStatus(); refreshMix(); }} /> : <p role="alert">{statusProblem}</p>) : <Skeleton variant={bootVariant} lines={bootVariant === 'vibes' ? 3 : bootVariant === 'library' ? 6 : 4} label="Opening your library" />}</main>;
  }
  if (newMember) {
    return (
      <main className="page" id="main" data-page-width="reading">
        <h1 className="display small">Welcome to SelectaDJ</h1>
        <OnboardingSpine request={media} workspaceId={workspaceId} deps={spineDeps} onDone={() => { setSpine(false); setSpineAsked(false); refreshStatus(); }}
          upload={canUploadTo ? () => navigate(canUploadTo) : undefined} />
      </main>
    );
  }
  // Make a Mix > Harmonic matches: the account's chord matches over everything it measured
  // (cloud.harmonic_matches, cloud only too), with key profiles measured on this device
  if (route.page === 'discover' && route.tab === 'harmonic' && (browserHarmonic || on('cloud.harmonic_matches')) && on('discover.harmonic')) return <BrowserHarmonicMatches resolveTrack={deviceTrack} hearTrack={at.resolveTrack} upload={uploadsPlace && { path: uploadsPlace.path, label: uploadsPlace.label }} />;
  // Workspace, with the tabs a browser can fill (cloud.workspace)
  if (route.page === 'workshop' && workspacePage) {
    return (
      <CloudWorkspace
        tab={route.tab}
        status={shared.status}
        workspaceId={workspaceId}
        openStore={openStore}
        connect={connect}
        stems={<StemsCard enabled={stems.enabled} store={stems.store} />}
        stemsShown={stems.enabled && !!stems.store}
        measuringKeys={browserHarmonic && on('discover.harmonic')}
        savedMixes={savedMixes}
        fileCheck={fileCheck}
        playback={{ refusal, speaker: playback.view?.speaker ?? null, phase: now.phase }}
        cloudStorage={at.cloudStorage}
        // cloud.move_to_cloud: draws nothing while the flag is off or no upload queue can run
        uploadAll={on('cloud.move_to_cloud') && coexisting && at.canUploadNow !== false ? <UploadEverything request={media} openStore={openStore} songsHere={shared.status.counts.ready ?? null} /> : undefined}
      />
    );
  }
  switch (route.page) {
    case 'library':
      // I84: on a remote, the Library's Play next follows the speaker's music, not this device's
      if (!devicesHere) return <CloudOnlyLibrary shared={remote ? { ...shared, now: remote.now } : shared} connected={connected} upload={uploadPlace} />;
      return <CloudLibrary shared={remote ? { ...shared, now: remote.now } : shared} connected={connected} cloudStorage={coexisting} uploads={at.canUploadNow !== false} connect={{ request: media, workspaceId, openStore, onAvailabilityChanged: () => sweepLapsed(true) }} />;
    case 'mixes':
      if (route.tab === 'mine' && drafts) return <><MyMixes {...shared} {...drafts} />{localExport}</>;
      if (route.tab === 'mine') return <><MyMixes {...shared} suppressDrafts>{on('drafts') && <SavedBrowserMixes workspaceId={workspaceId} recipes={recipes} request={request} setMixData={setMixData} refreshStatus={refreshStatus} player={shellPlayer} notify={notify} phase={playback.view?.speaker === 'here' || !on('devices.remote_control') ? now.phase : 'idle'} currentSeconds={runningTime(data.mix)} />}</MyMixes>{localExport}</>;
      // R8: a device with little music mixes the songs R1's device holds; hosted: HostedMakeAMix.tsx
      { const mixer = mixReady >= BROWSER_MIX_NEEDS ? <Mixes {...shared} status={{ ...shared.status, counts: { ...shared.status.counts, ready: mixReady } }} /> : (
        <MixesEmpty
          current={data.mix.length > 0 ? <CurrentMix mix={data.mix} mixName={data.name} now={now} player={shellPlayer} setView={shared.setView} analysisAvailable={false} /> : undefined}
          connected={connected}
          onSetUp={onboardingFinished(workspaceId) ? undefined : () => { setSpineAsked(true); setSpine(true); }}
          checking={importLive.phase === 'running' ? { checked: importLive.registered, total: importLive.total } : undefined}
          cloudOnly={cloudOnly}
          places={bothPlaces}
        />
      );
      // T-20261129-50b5: what this device has measured so far, while it is still measuring
      const measuring = devicesHere ? <MeasuringFindings workspaceId={workspaceId} cloud={cloud} during page /> : null;
      return <>{mixer}{measuring}{cloudAnalysis}{localExport}</>; }
    case 'listen':
      // something is playing on another device and this one does not hold that mix: the remote
      if (remote) return <RemoteListen remote={remote} playableHere={status?.counts.ready ?? 0} ways={playWays} refusal={playback.error} speakerSongs={holdings.speakerSongs} notice={where.notice} onDismissNotice={where.clearNotice} speaker={at.speakerLine} />;
      // nothing is playing (no speaker at all) and this device holds no music, but the person
      // has another device: play on one that has music (ADR-0475 R1, R2), or say which is
      // missing; never a Play button that cannot work here
      if (on('devices.remote_control') && !followsHere && status && holdings.devices && holdings.devices.some((device) => device.device_id !== playback.device?.id)) {
        return (
          <ControllerListen
            mixName={data.mix.length ? data.name : newest?.name ?? ''} mixSongs={data.mix.length || (newest?.songs ?? 0)} devices={holdings.devices} thisDeviceId={playback.device?.id ?? null}
            mixIds={data.mix.length ? songOrder : newest?.ids ?? []} ids={holdings.ids}
            now={playback.serverNow()} asking={playOn.state}
            onPlayOn={(device) => void playOn.ask(device, recipes.current() ?? newest?.mix_id ?? null)} notice={where.notice} onDismissNotice={where.clearNotice} hosted={coexisting && on('cloud.hosted_render')} speaker={at.speakerLine}
          />
        );
      }
      return (
        <>
          {refusal && <div className="page"><CannotPlayHere reason={refusal} /></div>}
          {data.mix.length ? <Now {...shared} now={devicesHere || now.notice !== NOTHING_PLAYABLE_NOTICE ? shared.now : { ...shared.now, notice: '' }} listenQueue={<><TransitionsGettingReady workspaceId={workspaceId} /><ListenQueue mix={data.mix} now={now} player={shellPlayer} /></>} noticeAction={<>{at.speakerLine}{output?.state === 'output_unverified' && <SoundCheck />}{on('cloud.local_media') && <QueueSources mix={data.mix} book={book} problemsOnly={!coexisting || !devicesHere} nothingPlays={now.notice === NOTHING_PLAYABLE_NOTICE} cloudOnly={cloudOnly} />}</>} /> : mixProblem ? <MixProblem onRetry={refreshMix} /> : <ListenEmpty connected={connected} playable={status?.counts.ready ?? 0} saved={savedMixes} cloudOnly={cloudOnly} places={bothPlaces} />}
        </>
      );
    case 'edit':
      // The account's drafts have an editor of their own; saved browser mixes are opened as the
      // current mix from My Mixes, so with account mixes off only the current mix has one here.
      if (route.draft !== null && drafts) return <AccountDraftEditor draftId={route.draft} shared={shared} request={request} actions={drafts} />;
      if (route.draft !== null) return <OnlyOnYourComputer title="Editing a saved draft" nearest={{ label: 'My Mixes', path: '/mixes/mine' }} />;
      if (mixProblem && !data.mix.length) return <MixProblem onRetry={refreshMix} />;
      // the Export panel may also make the file in the cloud library
      return <ExportElsewhere.Provider value={cloudFile ? CloudFileOffer : null}><Mix {...shared} {...(drafts ?? {})} key="current" /></ExportElsewhere.Provider>;
    case 'missing':
      return <PageNotFound />;
    case 'discover':
      // Word connections are answered in the browser (deviceMusicLinks.ts) while
      // discover.word_links is on for the account; with it off this page is as it was
      if (route.tab === 'words' && on('discover.word_links')) return <Links {...shared} tab="words" />;
      // falls through
    default: {
      const nearest = DESTINATIONS.find((place) => place.id === destinationOf(route) && place.id !== 'workspace') ?? DESTINATIONS.find((place) => place.id === 'library')!;
      return <OnlyOnYourComputer title={describeRoute(route).title} nearest={{ label: nearest.label, path: nearest.path }} />;
    }
  }
}
