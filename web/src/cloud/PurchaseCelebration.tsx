import { CSSProperties, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { feelOn, onFeelChange } from '../feel/root';
import { flagOn } from '../flags';
import { LucyFace } from '../lucy/face/LucyFace';
import { PageLink } from '../shell/PageLink';
import { DotMatrix } from '../ui/DotMatrix';
import type { DotMatrixDriver } from '../ui/dotMatrixEngine';
import { Icon, type IconName } from '../ui/Icon';
import { Notice } from './AccountLayout';

// What you bought, after Checkout (flag `billing.purchase_celebration`). Two states:
// - syncing: a short line while Stripe settles the payment (the page is already waiting on it),
//   with nothing that spins or loops;
// - active: what is now on, a receipt summary (plan, add-on if any, renewal date, "Cancel any
//   time"), and three tiles to start using what was bought.
// The tiles arrive one after another once, only with the feel's motion on (data-stagger, the
// same arrival the plan lines use); in Still, or with reduced motion, nothing moves at all.

export type PurchaseKind = 'plan' | 'pass' | 'addon' | 'pack';
export type LaunchTile = { title: string; words: string; href: string; icon: IconName };
export type Receipt = {
  plan: string;
  plan_label: string;
  interval: 'month' | 'year' | null;
  renews_at: number | null;
  ends_at: number | null;
  addon: { id: string; label: string; interval: 'month' | 'year' } | null;
  party_pass: { state: string; expires_at: number; room_id: string | null } | null;
};

/** Three ways to start using what was bought, by what it was and which plan the account is on. */
export function launchTiles(kind: PurchaseKind, plan: string): LaunchTile[] {
  if (kind === 'pass') {
    return [
      { title: 'Open your Pro room', words: 'Up to 100 guests, for up to 12 hours.', href: '/listen', icon: 'users' },
      { title: 'Put the room on the TV', words: 'Pair a big screen for the queue and the QR code.', href: '/listen', icon: 'system' },
      { title: 'Ask Lucy for the night', words: 'Lucy weaves the requests into your mix.', href: '/', icon: 'thread' },
    ];
  }
  if (kind === 'addon') {
    const uploadReady = flagOn('cloud.uploads');
    return [
      { title: uploadReady ? 'Upload your music' : 'Add your music', words: 'Your new room is ready for songs.', href: uploadReady ? '/upload' : '/library', icon: 'cloud' },
      { title: 'Open your library', words: 'Everything you upload plays everywhere you sign in.', href: '/library', icon: 'library' },
      { title: 'Plan a mix', words: 'Make a mix from your whole library.', href: '/mixes', icon: 'mixes' },
    ];
  }
  if (kind === 'pack') {
    return [
      { title: 'Ask Lucy', words: 'Your extra usage starts once the weekly share is used.', href: '/lucy', icon: 'thread' },
      { title: 'Plan a mix', words: 'Lucy plans it with you.', href: '/mixes', icon: 'mixes' },
      { title: 'Open your library', words: 'Pick the songs to start from.', href: '/library', icon: 'library' },
    ];
  }
  if (plan === 'premium') {
    return [
      { title: 'Open a Party Room', words: 'Guests scan a QR code and ask for songs.', href: '/listen', icon: 'users' },
      { title: 'Put it on the TV', words: 'The stage shows the queue, the votes and the vibe.', href: '/listen', icon: 'system' },
      { title: 'Plan with Lucy', words: 'Lucy Advanced, for the big night.', href: '/lucy', icon: 'thread' },
    ];
  }
  return [
    { title: 'Open a Hangout Room', words: 'Two a month, each for up to 15 guests.', href: '/listen', icon: 'users' },
    { title: 'Plan with Lucy', words: 'More of Lucy each week.', href: '/lucy', icon: 'thread' },
    { title: 'Make a mix', words: 'Start from the songs you love.', href: '/mixes', icon: 'mixes' },
  ];
}

/** A date as the receipt says it: "14 December 2026". */
export function receiptDate(seconds: number): string {
  return new Date(seconds * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
}

const INTERVAL_WORDS = { month: 'monthly', year: 'yearly' } as const;

function headline(kind: PurchaseKind, planLabel: string): string {
  if (kind === 'pass') return 'Your Party Night Pass is ready';
  if (kind === 'addon') return 'Your Cloud storage is ready';
  if (kind === 'pack') return 'Your Lucy pack is ready';
  return `You’re on ${planLabel}`;
}

export function PurchaseCelebration({ state, kind, planLabel, plan, receipt }: {
  state: 'syncing' | 'active';
  kind: PurchaseKind;
  planLabel: string;
  plan?: string;
  /** the receipt from `GET /api/billing/receipt`, once read; the summary waits for it */
  receipt: Receipt | null;
}) {
  const moving = useSyncExternalStore(onFeelChange, () => feelOn('motion'), () => false);
  const driver = useRef<DotMatrixDriver>(null);
  const pulsed = useRef(false);

  // Fire a single restrained radial activation pulse on the dot-matrix canvas once active.
  useEffect(() => {
    if (state === 'active' && moving && !pulsed.current) {
      pulsed.current = true;
      driver.current?.pulse({ x: 0.5, y: 0.5, strength: 1.0 });
    }
  }, [state, moving]);

  if (state === 'syncing') {
    return (
      <section className="cloud-celebrate" data-state="syncing" aria-busy="true" aria-label="Your purchase">
        <div className="cloud-celebrate-stage" aria-hidden="true">
          <DotMatrix lanes={null} driver={driver} className="cloud-celebrate-dots" />
        </div>
        <div className="cloud-celebrate-hero">
          <LucyFace size="peek" mood="working" label="Lucy activating your purchase" />
          <Notice tone="info" icon="clock">Syncing with Stripe. This takes a few seconds, and you can stay on this page.</Notice>
        </div>
      </section>
    );
  }
  const tiles = launchTiles(kind, receipt?.plan ?? plan ?? 'standard');
  const label = receipt?.plan_label ?? planLabel;
  const planInterval = receipt?.interval ? INTERVAL_WORDS[receipt.interval] : undefined;
  const addonInterval = receipt?.addon?.interval ? INTERVAL_WORDS[receipt.addon.interval] : undefined;
  return (
    <section className="cloud-celebrate" data-state="active" aria-labelledby="cloud-celebrate-title">
      <div className="cloud-celebrate-stage" aria-hidden="true">
        <DotMatrix lanes={null} driver={driver} className="cloud-celebrate-dots" />
      </div>
      <div className="cloud-celebrate-hero">
        <LucyFace size="peek" mood="done" interactive label="Lucy celebrating your upgrade. Press to say hello." />
        <div className="cloud-celebrate-copy">
          <h2 id="cloud-celebrate-title" className="cloud-celebrate-title"><Icon name="check" />{headline(kind, label)}</h2>
          {receipt && (
            <dl className="cloud-celebrate-receipt" data-testid="purchase-receipt">
              <div><dt>Plan</dt><dd>{planInterval ? `${label}, billed ${planInterval}` : label}</dd></div>
              {receipt.addon && <div><dt>Add-on</dt><dd>{addonInterval ? `${receipt.addon.label} Cloud storage, billed ${addonInterval}` : `${receipt.addon.label} Cloud storage`}</dd></div>}
              {kind === 'pass' && receipt.party_pass && <div><dt>Party Night Pass</dt><dd>{`Use it by ${receiptDate(receipt.party_pass.expires_at)}`}</dd></div>}
              {receipt.renews_at && <div><dt>Renews</dt><dd>{receiptDate(receipt.renews_at)}</dd></div>}
              {receipt.ends_at && <div><dt>Ends</dt><dd>{receiptDate(receipt.ends_at)}</dd></div>}
            </dl>
          )}
          <p className="cloud-celebrate-cancel">Cancel any time from this page. Nothing in your library is ever deleted.</p>
        </div>
      </div>
      <h3 className="cloud-celebrate-start">Start here</h3>
      <ul className="cloud-celebrate-tiles" data-stagger={moving || undefined}>
        {tiles.map((tile, index) => (
          <li key={tile.title} style={moving ? ({ '--i': index } as CSSProperties) : undefined}>
            <PageLink to={tile.href}>
              <span className="cloud-celebrate-mark" aria-hidden="true"><Icon name={tile.icon} /></span>
              <span><b>{tile.title}</b><span>{tile.words}</span></span>
            </PageLink>
          </li>
        ))}
      </ul>
    </section>
  );
}

type Api = <T>(path: string, init?: RequestInit, workspaceId?: string) => Promise<T>;

/** Reads the receipt once the purchase is active. A failed read leaves the summary out; the
 * headline, the cancel line and the tiles still show. */
export function useReceipt(api: Api | undefined, workspaceId: string | undefined, active: boolean): Receipt | null {
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  useEffect(() => {
    if (!active || !api || !workspaceId) { setReceipt(null); return undefined; }
    let live = true;
    setReceipt(null);
    api<Receipt>('/billing/receipt', undefined, workspaceId).then((said) => { if (live) setReceipt(said); }, () => undefined);
    return () => { live = false; };
  }, [active, api, workspaceId]);
  return receipt;
}
