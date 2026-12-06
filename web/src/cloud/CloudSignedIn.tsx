import { Suspense, useEffect, type Dispatch, type SetStateAction } from 'react';
import type { useAuth } from '@workos-inc/authkit-react';
import { lazyPage as lazy } from '../ui/staleBuild';
import { DeviceCheck, showsDeviceCheck } from '../devices/DeviceCheck';
import { RoomsCard, roomsCardShown } from '../rooms/RoomsCard';
import { LucyCloudSettings } from '../views/LucyCloudSettings';
import { accountFlagOn, flagListed, flagOn } from '../flags';
import { SettingsLayout, settingsPlaces } from './AccountLayout';
import { AccountPage, AccountStrip, dataGroupAbout } from './AccountPage';
import { CatalogLookups } from './CatalogLookups';
import type { AccountProblem } from './accountStates';
import { Skeleton } from '../ui/controls';
import { Account, holdsHostedStorage, idempotencyKey, isOverQuota, Page, pageShown, planName } from './api';
import { PrivacyNoticeDraft, showsPrivacyDraft } from './PrivacyNoticeDraft';
import { checkoutBody, checkoutProblem, Consent, rememberPlanBeforeCheckout, type useCheckoutReturn } from './checkout';
import { LIBRARY_STATES_FLAG } from './libraryState';
import { StorageMeter } from './Meters';
import { blockedByQuota } from './OverQuota';
import { LIBRARY_CHANGED_EVENT } from './cloudLibraryMedia';
import { WorkspaceNameOffer } from './WorkspaceNameOffer';
import { MustHaveSurvey } from './survey/MustHaveSurvey';
import { PageUploadChip } from './uploadPage/PageUploadChip';

const UploadsPanel = lazy(() => import('./Uploads').then((m) => ({ default: m.UploadsPanel })));
import { endUploadRuns } from './uploadPage/uploadRun';
import { isHostedAccount } from './deviceMusicGate';
import { accountNotices, morePanelFor } from './cloudAppPlaces';
import { musicHomesFor } from './musicHomes';
import { navigate } from '../router';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { DeviceDataCard } from './DeviceDataCard';
import { forgetWorkspaceOnDevice } from './deviceData';
import { endUploadQueue } from './cloudUploadQueue';
import { forgetAccountMeasured } from './accountFacts';
import { resetTransport } from './cloudTransport';
import { connectTaste } from './taste';
import { ListeningSwitch, LucyRemembers } from './TasteSettings';
import { DataSaverSetting } from './DataSaverSetting';
import { announceSignedOut, signOutWarning, whatTabsAreDoing } from './accountTabs';
import { businessShown, showsAdmin, type Operation } from './CloudApp';
import { CloudShell } from './CloudShell';

// What CloudApp draws for someone signed in with an account: the Cloud shell, and the account
// places behind More (settings, billing, uploads). It is its own download, so the sign-in page a
// visitor sees first does not fetch the account pages, the upload queue, Rooms or the devices
// panel; CloudApp asks for it as soon as a sign-in is known, alongside the account. Everything
// here was the end of CloudApp, moved unchanged: CloudApp still owns every piece of state.

// The venue tablet posture flow (ADR-0460) carries the browser engine too, so it loads only with
// `cloud.venue_tablet` on.
const VenuePosture = lazy(() => import('./venue/VenuePosture').then((module) => ({ default: module.VenuePosture })));
// The switcher is fetched only for an account with `business.workspaces` on (ADR-0453 D2).
const PersonalSwitcher = lazy(() => import('../business/switcher/PersonalSwitcher'));
// The account places behind More load when one is opened, under the shell's page skeleton
// (T-20261130-78ca): Plan & billing, and the account page's data, storage, labs and danger parts.
const Billing = lazy(() => import('./Billing').then((module) => ({ default: module.Billing })));
const AccountData = lazy(() => import('./AccountData').then((module) => ({ default: module.AccountData })));
const AccountDanger = lazy(() => import('./AccountData').then((module) => ({ default: module.AccountDanger })));
const MusicStorageSection = lazy(() => import('./MusicStorageSettings').then((module) => ({ default: module.MusicStorageSection })));
const ReconciliationPanel = lazy(() => import('./migration/ReconciliationPanel').then((module) => ({ default: module.ReconciliationPanel })));
const DeviceMusicLabs = lazy(() => import('./labs/DeviceMusicLabs').then((module) => ({ default: module.DeviceMusicLabs })));

const PATHS: Record<Page, string> = { home: '/', listen: '/listen', library: '/library', uploads: '/upload', billing: '/account/billing', settings: '/account' };

type Auth = ReturnType<typeof useAuth>;

export type CloudSignedInProps = {
  account: Account;
  user: { id: string; email: string };
  api: <T>(path: string, init?: RequestInit, workspaceId?: string) => Promise<T>;
  getAccessToken: Auth['getAccessToken'];
  signOut: Auth['signOut'];
  refreshAccount: () => Promise<void>;
  operate: (operation: Operation, work: () => Promise<void>) => Promise<void>;
  busy: (operation: Operation) => boolean;
  checkout: ReturnType<typeof useCheckoutReturn>;
  consentVersion: string;
  checkoutError: string;
  setCheckoutError: (words: string) => void;
  signOutAsk: string | null;
  setSignOutAsk: Dispatch<SetStateAction<string | null>>;
  openAdmin: () => void;
  openPath: (next: string) => void;
  localFirst: boolean;
  workspaceRequest: <T>(path: string, init?: RequestInit) => Promise<T>;
  error: string;
  notice: string;
  setError: (words: string) => void;
  setNotice: (words: string) => void;
  problem: { kind: AccountProblem; message: string } | null;
  retryAccount: () => Promise<void>;
  /** `cloud.account_states` on: addresses are matched exactly */
  exact: boolean;
  /** the address shown, without its query */
  place: string;
  renewing: boolean;
  /** the event stream is blocked and the connection is up, so pages are polling */
  polling: boolean;
};

export function CloudSignedIn(props: CloudSignedInProps) {
  const { account, user, api, getAccessToken, signOut, refreshAccount, operate, busy, checkout, consentVersion, checkoutError, setCheckoutError } = props;
  const { signOutAsk, setSignOutAsk, openAdmin, openPath, localFirst, workspaceRequest, error, notice, setError, setNotice, problem, retryAccount, exact, place, renewing, polling } = props;
  // the member's taste (favourites, what they play and skip, the browser's mixes: cloud/taste.ts)
  // asks with this workspace's request, and lets go of it on sign-out or a change of workspace
  const tasteWorkspace = account?.workspace.id;
  useEffect(() => (tasteWorkspace ? connectTaste(workspaceRequest) : undefined), [workspaceRequest, tasteWorkspace]);

  const openCheckout = async (plan: 'standard' | 'premium', interval: 'month' | 'year', consent: Consent) => {
    if (!account) return;
    setCheckoutError('');
    await operate('checkout', async () => {
      try {
        const result = await api<{ url: string }>('/billing/checkout', {
          method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() },
          body: JSON.stringify(checkoutBody(plan, interval, consent, consentVersion, checkout === 'cancelled')),
        }, account.workspace.id);
        rememberPlanBeforeCheckout(account.entitlement.plan);
        window.location.assign(result.url);
      } catch (problem) {
        // said beside the button that was pressed (Billing's hint line), not in a banner far above
        setCheckoutError(checkoutProblem(problem));
      }
    });
  };

  const openPortal = async (flow?: 'cancel') => {
    if (!account) return;
    await operate('portal', async () => {
      const result = await api<{ url: string }>('/billing/portal', {
        method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() },
        // 'cancel' opens Stripe's portal straight at cancelling (billing.one_click_cancel)
        body: JSON.stringify({ return_url: `${window.location.origin}/account/billing`, ...(flow === 'cancel' ? { cancel: true } : {}) }),
      }, account.workspace.id);
      window.location.assign(result.url);
    });
  };

  const signOutEverywhere = async () => {
    if (!account) return;
    await operate('everywhere', async () => {
      await api('/account/sign-out-everywhere', { method: 'POST' }, account.workspace.id);
      signOut({ returnTo: window.location.origin });
    });
  };

  // Account page's confirmation (AccountDanger) calls deleteAccount once answered.
  const deleteAccount = async () => {
    await operate('delete', async () => {
      await api('/account', { method: 'DELETE' }, account?.workspace.id);
      // ADR-0469: a deleted account leaves nothing on this device (song index, folder, marker).
      if (account) await forgetWorkspaceOnDevice(account.workspace.id);
      signOut({ returnTo: window.location.origin });
    });
  };

  const businessEntry = account && businessShown(account) ? <Suspense fallback={<Skeleton variant="rows" lines={1} label="Loading workspace switcher" />}><PersonalSwitcher api={api} account={account} open={openPath} /></Suspense> : null;
  const quotaBlock = blockedByQuota(account);
  // R12: say first what signing out stops in any tab; sign this device out on the server (its
  // playback ends cleanly and it leaves the account's device list), tell the other tabs, then go
  const leave = async () => {
    setSignOutAsk(null);
    await endUploadQueue().catch(() => undefined); // signing out goes on even when the upload queue will not stop cleanly
    endUploadRuns();
    forgetAccountMeasured();
    resetTransport();
    const here = account ? (() => { try { return localStorage.getItem(`selecta.device.${account.workspace.id}`); } catch { return null; } })() : null;
    // the device leaves the list when its lease runs out; signing out goes on
    if (here && account) await api(`/devices/${encodeURIComponent(here)}/sign-out`, { method: 'POST' }, account.workspace.id).catch(() => undefined);
    announceSignedOut(user.id);
    await signOut({ returnTo: window.location.origin });
  };
  const signOutHere = () => {
    void whatTabsAreDoing().then((busy) => { const warning = signOutWarning(busy); if (warning) setSignOutAsk(warning); else void leave(); });
  };
  const goShell = (next: Page) => navigate(PATHS[next]);
  const lucySettings = accountFlagOn('lucy', account.features) && accountFlagOn('account.lucy_settings', account.features);
  const labsShown = flagOn('cloud.local_first_labs') || account.experience?.local_first === true;
  const places = settingsPlaces({ devices: flagOn('devices'), lucy: lucySettings, advanced: showsDeviceCheck(account.features) || flagOn('cloud.venue_tablet') || labsShown });
  const settingsPanel = <AccountPage
    places={places}
    profile={[
      <AccountStrip email={user.email} plan={planName(account)} workspace={account.workspace.name} onSignOut={signOutHere} onStaffConsole={showsAdmin(account) ? openAdmin : undefined} />,
      businessEntry,
      <WorkspaceNameOffer account={account} rename={async (name) => { await api('/account/workspace-name', { method: 'PUT', body: JSON.stringify({ name }) }, account.workspace.id); await refreshAccount(); }} />,
      roomsCardShown(account) && <RoomsCard account={account} go={goShell} toRooms={() => navigate('/rooms')} />,
    ]}
    lucy={[lucySettings && <LucyCloudSettings request={workspaceRequest} features={account.features} />, lucySettings && <LucyRemembers request={workspaceRequest} />]}
    dataAbout={dataGroupAbout({
      musicStorage: accountFlagOn('account.music_storage', account.features) && account.experience?.music_storage?.can_use_cloud === true,
      deviceData: localFirst && flagOn('cloud.local_media') && !flagOn('cloud.workspace'),
    })}
    data={[
      <AccountData token={getAccessToken} workspaceId={account.workspace.id} features={account.features} withAudio={holdsHostedStorage(account)} deviceMusic={localFirst && flagOn('library.places')} />,
      accountFlagOn('account.music_storage', account.features) && <MusicStorageSection api={api} workspaceId={account.workspace.id} onModeChanged={() => void refreshAccount()} />,
      localFirst && isHostedAccount(account) && accountFlagOn('cloud.stored_media', account.features) && <ReconciliationPanel request={workspaceRequest} />,
      localFirst && flagOn('cloud.local_media') && !flagOn('cloud.workspace') && <DeviceDataCard workspaceId={account.workspace.id} onCleared={() => window.location.reload()} />,
      flagOn('library.art_lookup') && <CatalogLookups request={workspaceRequest} />,
      <ListeningSwitch />,
      <DataSaverSetting />,
      showsPrivacyDraft(account.features) && <PrivacyNoticeDraft />,
    ]}
    advanced={[
      labsShown && <DeviceMusicLabs request={<T,>(path: string, init?: RequestInit) => api<T>(path, init, account.workspace.id)} onChanged={() => void refreshAccount()} />,
      showsDeviceCheck(account.features) && <DeviceCheck />,
      flagOn('cloud.venue_tablet') && <Suspense fallback={<Skeleton variant="rows" lines={2} label="Loading venue posture" />}><VenuePosture workspaceId={account.workspace.id} places={{ localFirst, devices: flagOn('devices'), rooms: flagOn('rooms'), library: localFirst || pageShown(account, 'library') }} /></Suspense>,
    ]}
    danger={[<AccountDanger busy={busy('everywhere') || busy('delete')} onSignOutEverywhere={signOutEverywhere} onDelete={deleteAccount} />]}
  />;
  const billing = <SettingsLayout current="billing" places={places}><Billing account={account} busy={busy('checkout') || busy('portal')} phase={checkout} consentVersion={consentVersion} error={checkoutError} blocked={isOverQuota(account)} onCheckout={(plan, interval, consent) => void openCheckout(plan, interval, consent)} onPortal={(flow) => void openPortal(flow)} api={api} workspaceId={account.workspace.id} /></SettingsLayout>;
  const uploaded = () => { void refreshAccount(); window.dispatchEvent(new Event(LIBRARY_CHANGED_EVENT)); };
  const uploads = <Suspense fallback={<Skeleton variant="rows" lines={4} label="Loading uploads" />}><UploadsPanel api={api} workspaceId={account.workspace.id} setError={setError} setNotice={setNotice} blocked={quotaBlock} onAccepted={uploaded} perFile={flagOn(LIBRARY_STATES_FLAG)} side={flagOn('cloud.page_layout') ? <StorageMeter account={account} /> : undefined} account={account} /></Suspense>;
  // cloud.upload_page: songs chosen on Upload music keep uploading on every page, shown in one line above it
  const uploadLine = flagListed('cloud.upload_page') && pageShown(account, 'uploads') && <PageUploadChip api={api} workspaceId={account.workspace.id} onAccepted={uploaded} />;
  // The account places behind More, and the account's notices for the Cloud shell's banner (cloudAppPlaces.tsx)
  const morePanel = morePanelFor({ account, api, settingsPanel, billing, uploads, places, oneShell: true });
  const { all: shellNotices, groups: noticeGroups } = accountNotices({
    account, connectionBanner: false, exact, go: goShell, problem, onRetry: () => void retryAccount(),
    onBillingPage: place === PATHS.billing, portalBusy: busy('portal'), onPortal: () => void openPortal(), renewing, polling: polling,
  });
  // account.must_have_survey: one quiet question for a member who has really used SelectaDJ; it
  // draws nothing until it is due and the moment is quiet (survey/MustHaveSurvey.tsx)
  const survey = !account.user.suspended && <MustHaveSurvey api={api} account={account} />;
  const shellFeedback = <><Feedback error={problem && error === problem.message ? '' : error} notice={notice} />{survey}</>;

  return (
    <>
      <CloudShell api={api} account={account} more={morePanel} notices={<>{shellNotices}{uploadLine}</>} accountNotices={{ ...noticeGroups, progress: <>{noticeGroups.progress}{uploadLine}</> }} feedback={shellFeedback} onSignOut={signOutHere} onStaffConsole={showsAdmin(account) ? openAdmin : undefined} musicHomes={musicHomesFor(account, localFirst)} />
      {signOutAsk && <ConfirmDialog title="Sign out?" body={signOutAsk} confirmLabel="Sign out" cancelLabel="Cancel" onConfirm={() => void leave()} onClose={() => setSignOutAsk(null)} />}
    </>
  );
}

function Feedback({ error, notice }: { error: string; notice: string }) {
  if (!error && !notice) return null;
  return <div className={error ? 'cloud-feedback error' : 'cloud-feedback'} role={error ? 'alert' : 'status'}>{error || notice}</div>;
}

export { AccountStrip };
