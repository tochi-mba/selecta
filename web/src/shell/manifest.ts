import { flagOn, Gate, gateOpen, visible, type FlagId } from '../flags';
import type { IconName } from '../ui/Icon';
import { pathOf, type Route, type WorkshopTab } from '../router';

/** Every place in the app in one list: what it's called, where it lives and what it belongs to. The
 * navigation, page titles, breadcrumbs and the command palette all read this, so they can't disagree.
 * The older addresses stay the real ones. `router.ts` holds the friendlier aliases. */

export type DestinationId = 'listen' | 'explore' | 'mine' | 'library' | 'workspace';
export type MoreDestinationId = 'account' | 'billing' | 'devices' | 'rooms' | 'workspace' | 'uploads' | 'listening_room';

export type ShellMode = 'local' | 'cloud';
/** A Cloud-only page in More, by its address. Local addresses stay `Route`s, untouched. */
export type MoreRoute = { page: 'more'; id: MoreDestinationId };
/** Hosted Cloud's overview, its first page (`cloud.hosted_shell`). Local addresses never make it. */
export type HomeRoute = { page: 'home' };
/** Every page the shell can be on, in either mode. */
export type ShellRoute = Route | MoreRoute | HomeRoute;
/** The two independent Cloud grants the server decides per account (`experience` on /api/account). */
export type Experience = { local_first: boolean; hosted: boolean };

/** What a destination needs to be there at all (ADR-0462, BF-0462-01). Every part must hold.
 * `flag` is a registry flag id, `experience` one of the account's Cloud grants, `capability` a
 * measured device capability (the ADR-0460 probe), never a guess from the user agent. */
export type DestinationRequirements = {
  modes?: readonly ShellMode[];
  flag?: FlagId;
  /** At least one of these flags (Cloud only): how one destination serves both Cloud shells. */
  anyFlag?: readonly FlagId[];
  experience?: keyof Experience;
  capability?: string;
};
export type Destination = { id: DestinationId; label: string; path: string; icon: IconName; about: string; requires?: DestinationRequirements };
/** `relabel`: another label while a flag is on (library.places calls uploading "Upload music",
 * as the Library's Add music now holds every way to add songs). `whenLocked: 'address'`: while a
 * plan locks its flag (the account names the plan that unlocks it), More leaves it out but its
 * address still opens it, as its page says what the plan leaves out (`lockedMoreDestinations`). */
export type MoreDestination = { id: MoreDestinationId; label: string; path: string; about: string; requires: DestinationRequirements; relabel?: { flag: FlagId; label: string }; whenLocked?: 'address' };
export type DestinationContext = {
  mode: ShellMode;
  feature: (id: FlagId) => boolean;
  /** The account's decided experience; absent before the account is read, which grants nothing. */
  experience?: Experience | null;
  /** Measured capabilities; absent means none has been measured, which grants nothing. */
  capability?: (id: string) => boolean;
};

/** One requirement evaluator for local and personal Cloud navigation (ADR-0462).
 *
 * Local mode is the reference and stays exactly as it was: past the mode check a requirement is
 * permissive there, because the local shell's flags already reflow through its own Gate lists
 * (`visible`, `routeOn`) and the flag sweep is the oracle for them. Cloud checks every part. */
export function destinationVisible<T extends { requires?: DestinationRequirements }>(destination: T, context: DestinationContext): boolean {
  const needs = destination.requires;
  if (!needs) return true;
  if (needs.modes && !needs.modes.includes(context.mode)) return false;
  if (context.mode === 'local') return true;
  if (needs.flag && !context.feature(needs.flag)) return false;
  if (needs.anyFlag && !needs.anyFlag.some((id) => context.feature(id))) return false;
  if (needs.experience && context.experience?.[needs.experience] !== true) return false;
  return !needs.capability || context.capability?.(needs.capability) === true;
}

export function destinationsFor(context: DestinationContext): Destination[] {
  return DESTINATIONS.filter((destination) => destinationVisible(destination, context));
}

/** Cloud's own surfaces live behind More, inside the one manifest, never in a second navigation
 * (ADR-0463). Uploads are a granted hosted mode, never a step: they appear only for an account
 * with the hosted experience and the uploads flag. */
export const MORE_DESTINATIONS: readonly MoreDestination[] = [
  { id: 'account', label: 'Account', path: '/account', about: 'Your sign-in, data and Lucy settings', requires: { modes: ['cloud'] } },
  { id: 'billing', label: 'Plan & billing', path: '/account/billing', about: 'Your plan, usage and payments', requires: { modes: ['cloud'] } },
  { id: 'devices', label: 'Devices', path: '/account/devices', about: 'The browsers signed in to play, and which one is the speaker', requires: { modes: ['cloud'], flag: 'devices' } },
  // a plan without Rooms keeps /rooms (T-20261129-2b49): its page has the plan that has them, a
  // room still open after a downgrade and the totals of the rooms hosted before
  { id: 'rooms', label: 'Rooms', path: '/rooms', about: 'Host a request room for your guests', requires: { modes: ['cloud'], flag: 'rooms' }, whenLocked: 'address' },
  { id: 'workspace', label: 'This device', path: '/workshop', about: 'The music connected on this device and the storage it uses', requires: { modes: ['cloud'], experience: 'local_first' } },
  { id: 'uploads', label: 'Add music', path: '/upload', about: 'Upload songs to your cloud library', requires: { modes: ['cloud'], flag: 'cloud.uploads', experience: 'hosted' }, relabel: { flag: 'library.places', label: 'Upload music' } },
  // tools.listening_room: judging transitions by ear, on this device's own music (listening-room/)
  { id: 'listening_room', label: 'Listening Room', path: '/listening-room', about: 'Hear transitions from your mix two ways, without knowing which is which, and say which sounds better', requires: { modes: ['cloud'], flag: 'tools.listening_room', experience: 'local_first' } },
];

export function moreDestinationsFor(context: DestinationContext): MoreDestination[] {
  return MORE_DESTINATIONS.filter((destination) => destinationVisible(destination, context))
    .map((destination) => (destination.relabel && context.feature(destination.relabel.flag) ? { ...destination, label: destination.relabel.label } : destination));
}

/** The More destinations a plan locks that still open by their address (`whenLocked`), though
 * More leaves them out: everything else they need holds, and `locked(flag)` says a plan locks
 * their flag (the account's `feature_locks` names the plan that unlocks it). */
export function lockedMoreDestinations(context: DestinationContext, locked: (flag: FlagId) => boolean): MoreDestination[] {
  return MORE_DESTINATIONS.filter((destination) => {
    const flag = destination.requires.flag;
    if (destination.whenLocked !== 'address' || !flag || context.feature(flag) || !locked(flag)) return false;
    return destinationVisible(destination, { ...context, feature: (id) => id === flag || context.feature(id) });
  });
}

/** A More destination opened by its address, for the Cloud shell; null for any other address. */
export function moreRouteOf(pathname: string): MoreRoute | null {
  const path = pathname.replace(/\/+$/, '') || '/';
  const found = MORE_DESTINATIONS.find((destination) => destination.path === path);
  return found ? { page: 'more', id: found.id } : null;
}

/** A list in words, `a, b and c`, of whichever parts are there. */
export function listed(parts: (string | false)[]): string {
  const shown = parts.filter((part): part is string => !!part);
  return shown.length <= 1 ? shown.join('') : `${shown.slice(0, -1).join(', ')} and ${shown[shown.length - 1]}`;
}

/** What each destination holds, naming only what this build has. */
export function aboutOf(id: DestinationId): string {
  switch (id) {
    case 'listen': return listed(['What’s playing', 'what’s next', flagOn('listen.lyrics') && 'the lyrics']);
    case 'explore': return 'Choose an idea, shape the journey, then play, edit or save it';
    case 'mine': return `Your current mix${flagOn('drafts') ? `, your drafts${flagOn('render_line') ? ' and the render line' : ''}` : ''}`;
    case 'library': return flagOn('library.corrections') ? 'Every song, with its details and corrections' : 'Every song, with its details';
    case 'workspace': return listed(['Analysis', flagOn('library.folders') && 'folders', flagOn('workspace.storage') && 'storage', (flagOn('learning.memory') || flagOn('listening_study')) && 'learning', flagOn('workspace.diagnostics') && 'diagnostics']);
  }
}

export const DESTINATIONS: Destination[] = [
  { id: 'listen', label: 'Listen', path: '/listen', icon: 'music', about: 'What’s playing, what’s next and the lyrics' },
  // In Cloud, browser-first (`cloud.local_first`) has all three; the hosted shell, which reads
  // `cloud.local_first` as off, has Make a Mix with `cloud.mix_create` and the Library with
  // `cloud.stored_media`, and no My Mixes. Local mode is permissive, so it is untouched.
  // `cloud.one_shell`: the Cloud shell for an account with no music on its devices has My Mixes too.
  { id: 'explore', label: 'Make a Mix', path: '/mixes', icon: 'explore', about: 'Choose an idea, shape the journey, then play, edit or save it', requires: { anyFlag: ['cloud.local_first', 'cloud.mix_create'] } },
  { id: 'mine', label: 'My Mixes', path: '/mixes/mine', icon: 'mixes', about: 'Your current mix, your drafts and the render line', requires: { anyFlag: ['cloud.local_first', 'cloud.one_shell'] } },
  { id: 'library', label: 'Library', path: '/library', icon: 'library', about: 'Every song, with its details and corrections', requires: { anyFlag: ['cloud.local_first', 'cloud.stored_media'] } },
  // Analysis and learning are this computer's server. Browser-first Cloud has its own Workspace
  // (`cloud.workspace`, cloud/CloudWorkspace.tsx) with the tabs a browser can fill; the hosted
  // shell reads that flag as off. Local mode is permissive, so it is untouched.
  { id: 'workspace', label: 'Workspace', path: '/workshop', icon: 'settings', about: 'Analysis, folders, storage, learning and diagnostics', requires: { flag: 'cloud.workspace' } },
];

/** The kill switch's navigation: the older labels, over the very same pages. */
const CLASSIC: ({ path: string; label: string; icon: IconName; pages: Route['page'][] } & Gate)[] = [
  { path: '/listen', label: 'Listen', icon: 'music', pages: ['listen'] },
  { path: '/mixes', label: 'Mixes', icon: 'mixes', pages: ['mixes', 'edit', 'lucy'] },
  { path: '/library', label: 'Library', icon: 'library', pages: ['library'] },
  { path: '/discover', label: 'Discover', icon: 'discover', pages: ['discover'], anyFlag: ['discover.word_links', 'discover.harmonic'] },
  { path: '/workshop', label: 'Workshop', icon: 'settings', pages: ['workshop', 'listening'] },
];

/** The classic navigation in this build. Discover goes to whichever of its pages is there. */
export function classicDestinations() {
  return visible(CLASSIC).map((item) => (item.path === '/discover' && !flagOn('discover.word_links') ? { ...item, path: '/discover/harmonic' } : item));
}

const EXPLORE: ({ path: string; label: string } & Gate)[] = [
  { path: '/mixes', label: 'Mix ideas' },
  { path: '/discover', label: 'Word connections', flag: 'discover.word_links' },
  { path: '/discover/harmonic', label: 'Harmonic matches', flag: 'discover.harmonic' },
];

/** Make a Mix's tabs in this build. With only one left, a page shows no tabs at all. */
export function exploreTabs() {
  return visible(EXPLORE);
}

const WORKSPACE: ({ tab: WorkshopTab; label: string; path: string } & Gate)[] = [
  { tab: 'overview', label: 'Overview', path: '/workshop' },
  { tab: 'analysis', label: 'Analysis', path: '/workshop/analysis' },
  { tab: 'sources', label: 'Sources', path: '/workshop/sources', flag: 'library.folders' },
  { tab: 'storage', label: 'Storage', path: '/workshop/storage', anyFlag: ['workspace.storage', 'workspace.backup'] },
  { tab: 'learning', label: 'Learning', path: '/workshop/learning', anyFlag: ['learning.memory', 'listening_study'] },
  { tab: 'diagnostics', label: 'Diagnostics', path: '/workshop/diagnostics', flag: 'workspace.diagnostics' },
];

/** Workspace's tabs in this build: a tab with nothing left in it is gone. */
export function workspaceTabs() {
  return visible(WORKSPACE);
}

/** The page to show for an address: itself, or Not Found when this build doesn't have it. */
export function shownRoute(route: Route): Route {
  return routeOn(route) ? route : { page: 'missing', path: pathOf(route) };
}

/** Whether this build has the page at all. A page that's off is Not Found, as if never built. */
export function routeOn(route: Route): boolean {
  switch (route.page) {
    case 'edit': return gateOpen({ flag: route.draft === null ? 'editor' : ['editor', 'drafts'] });
    case 'discover': return flagOn(route.tab === 'harmonic' ? 'discover.harmonic' : 'discover.word_links');
    case 'workshop': {
      const tab = WORKSPACE.find((item) => item.tab === route.tab);
      return !tab || gateOpen(tab);
    }
    case 'listening': return flagOn('listening_study');
    case 'lucy': return flagOn('lucy');
    default: return true;
  }
}

export function destinationOf(route: ShellRoute): DestinationId | null {
  switch (route.page) {
    case 'more':
    case 'home': return null;
    case 'listen': return 'listen';
    case 'mixes': return route.tab === 'mine' ? 'mine' : 'explore';
    case 'discover':
    case 'lucy': return 'explore';
    case 'edit': return 'mine';
    case 'library': return 'library';
    case 'workshop':
    case 'listening': return 'workspace';
    case 'missing': return null;
  }
}

export type Crumb = { label: string; path?: string };

/** What this page is called, and how it fits under where it belongs. */
export function describeRoute(route: ShellRoute): { title: string; crumbs: Crumb[] } {
  const explore: Crumb = { label: 'Make a Mix', path: '/mixes' };
  const mine: Crumb = { label: 'My Mixes', path: '/mixes/mine' };
  const workspace: Crumb = { label: 'Workspace', path: '/workshop' };
  switch (route.page) {
    case 'listen': return { title: 'Listen', crumbs: [{ label: 'Listen' }] };
    case 'mixes': return route.tab === 'mine'
      ? { title: 'My Mixes', crumbs: [{ label: 'My Mixes' }] }
      : { title: 'Make a Mix', crumbs: [{ label: 'Make a Mix' }] };
    case 'edit': return route.draft === null
      ? { title: 'Edit current mix', crumbs: [mine, { label: 'Edit current mix' }] }
      : { title: 'Edit draft', crumbs: [mine, { label: 'Edit draft' }] };
    case 'library': return { title: 'Library', crumbs: [{ label: 'Library' }] };
    case 'discover': return route.tab === 'harmonic'
      ? { title: 'Harmonic matches', crumbs: [explore, { label: 'Harmonic matches' }] }
      : { title: 'Word connections', crumbs: [explore, { label: 'Word connections' }] };
    case 'workshop': {
      if (route.tab === 'overview') return { title: 'Workspace', crumbs: [{ label: 'Workspace' }] };
      const label = WORKSPACE.find((item) => item.tab === route.tab)?.label ?? 'Workspace';
      return { title: label, crumbs: [workspace, { label }] };
    }
    case 'listening': return { title: 'Listening study', crumbs: [workspace, { label: 'Listening study' }] };
    case 'lucy': return { title: 'Lucy', crumbs: [explore, { label: 'Lucy' }] };
    case 'missing': return { title: 'Not found', crumbs: [{ label: 'Not found' }] };
    case 'home': return { title: 'Overview', crumbs: [{ label: 'Overview' }] };
    case 'more': {
      const label = MORE_DESTINATIONS.find((item) => item.id === route.id)?.label ?? 'More';
      return { title: label, crumbs: [{ label }] };
    }
  }
}
