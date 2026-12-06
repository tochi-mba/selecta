// /pair?code=XXXXXX (T-20261129-50ea, ADR-0453): the address an unpaired kiosk player names and its
// QR opens on a manager's phone. It finds the venues this person can see in their organisations:
// with one, it opens that venue's Players with the code filled in; with more, it asks which. The
// zone is chosen there, and the pair route decides who may pair (owner, admin or venue manager).
// Flag `business.pair_page`; off, CloudApp sends /pair to SelectaDJ itself, as before.

import { useEffect, useState } from 'react';
import type { Api } from '../cloud/api';
import { businessApi } from './api';
import type { OrgRecord, VenueRecord } from './apiTypes';
import { PATHS } from './context';
import { PAIR_START_COPY as C } from './copy/onboarding';
import { cleanCode, codeOk } from './forms/PairingCodeEntry';

export type PairPlace = { org: OrgRecord; venue: VenueRecord };

/** Every venue this person can see, by organisation. */
export async function pairPlaces(api: Api): Promise<PairPlace[]> {
  const orgs = await businessApi(api, '').listOrgs();
  const found = await Promise.all(orgs.map(async (org) => {
    const venues = await businessApi(api, org.workspace_id ?? org.id).listVenues();
    return venues.filter((venue) => venue.status !== 'archived').map((venue) => ({ org, venue }));
  }));
  return found.flat();
}

/** Where the venue's Players are, with the code from the player when it is a whole one. */
export function pairTarget(place: PairPlace, code: string | null): string {
  const path = PATHS.venue(place.org.id, place.venue.id);
  return code && codeOk(code) ? `${path}?code=${encodeURIComponent(cleanCode(code))}` : path;
}

type State = { kind: 'finding' } | { kind: 'choose'; places: PairPlace[] } | { kind: 'none' } | { kind: 'failed' };

export default function PairStart({ api, onOpen, places = pairPlaces }: { api: Api; onOpen: (path: string) => void; places?: (api: Api) => Promise<PairPlace[]> }) {
  const [code] = useState(() => new URLSearchParams(window.location.search).get('code'));
  const [state, setState] = useState<State>({ kind: 'finding' });
  useEffect(() => {
    let live = true;
    places(api).then((found) => {
      if (!live) return;
      if (found.length === 1) { onOpen(pairTarget(found[0], code)); return; }
      setState(found.length ? { kind: 'choose', places: found } : { kind: 'none' });
    }, () => { if (live) setState({ kind: 'failed' }); });
    return () => { live = false; };
  }, [api, code, onOpen, places]);
  const several = state.kind === 'choose' && new Set(state.places.map((place) => place.org.id)).size > 1;
  return (
    <main className="biz biz-runtime" id="main">
      <h1>{C.title}</h1>
      {code && !codeOk(code) && <p role="alert">{C.badCode}</p>}
      {state.kind === 'finding' && <p role="status">{C.finding}</p>}
      {state.kind === 'choose' && <>
        <p>{C.choose}</p>
        <ul className="biz-list">
          {state.places.map((place) => (
            <li key={`${place.org.id}:${place.venue.id}`}>
              <a href={pairTarget(place, code)} onClick={(event) => { event.preventDefault(); onOpen(pairTarget(place, code)); }}>
                {place.venue.name}{several ? `, ${place.org.name}` : ''}
              </a>
            </li>
          ))}
        </ul>
      </>}
      {state.kind === 'none' && <p role="status">{C.none}</p>}
      {state.kind === 'failed' && <p role="alert">{C.failed}</p>}
      {(state.kind === 'none' || state.kind === 'failed') && <button type="button" onClick={() => onOpen('/')}>{C.home}</button>}
    </main>
  );
}
