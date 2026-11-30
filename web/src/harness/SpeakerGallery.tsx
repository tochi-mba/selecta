// `/cloud-harness.html?page=speaker`: where the music plays (devices.speaker_picker) and the
// notices that never move the page (cloud.status_line), on invented devices, with no account and
// no server. The chips, the Play on list and the floating notice line are the real components; the
// rows come from the real model (devices/speakerSwitch.ts). `&sheet=remote|here|tab|offline|background|none|asking`
// opens the list in that state; `&notes=1` shows the status line with three notices at once.
import { useEffect, useState } from 'react';
import '../styles/tokens.css';
import '../styles/boot.css';
import '../style.css';
import '../styles/shell.css';
import '../styles/polish.css';
import '../styles/foundation.css';
import '../styles/icons.css';
import '../styles/depth.css';
import '../styles/typography.css';
import '../styles/cloud-ui.css';
import '../styles/cloud-shell.css';
import '../cloud/cloud.css';
import '../devices/devices.css';
import { NoticeStack } from '../cloud/NoticeStack';
import { StatusNotes, useStatusLine } from '../cloud/StatusNotes';
import { PlayOnSheet } from '../devices/PlayOnSheet';
import { SpeakerChip } from '../devices/SpeakerChip';
import { chipWords, musicUnderWay, playOnRows, type SpeakerNow } from '../devices/speakerSwitch';
import type { AskState } from '../devices/playOn';
import type { Situation } from '../devices/whereToPlay';
import { LiveRegion } from '../ui/controls';
import { Toaster } from '../ui/toasts';

const params = new URLSearchParams(location.search);
const NOW = 1_800_000_000;
const MIX = Array.from({ length: 12 }, (_, index) => index + 1);
const situation: Situation = {
  thisDeviceId: 'phone', defaultId: 'laptop', speaker: null, mixIds: MIX,
  devices: [
    { device_id: 'phone', name: 'Safari on iPhone', last_seen_at: NOW, online: true, songs: 0, reported_at: null },
    { device_id: 'laptop', name: 'Tochi’s laptop', last_seen_at: NOW - 5, online: true, songs: 2900, reported_at: NOW - 60 },
    { device_id: 'tv', name: 'Living room TV', last_seen_at: NOW - 20, online: true, songs: 0, reported_at: null },
    { device_id: 'desk', name: 'Studio desktop', last_seen_at: NOW - 30, online: true, songs: 40, reported_at: NOW - 600 },
    { device_id: 'tablet', name: 'Kitchen tablet', last_seen_at: NOW - 3 * 3600, online: false, songs: 0, reported_at: null },
  ],
  ids: new Map([['laptop', new Set(MIX)], ['desk', new Set([101, 102])]]),
  cloud: { ids: new Set(MIX.slice(0, 9)), songs: 9 },
};

const STATES: Record<string, { now: SpeakerNow; label: string }> = {
  remote: { label: 'A phone, the laptop playing', now: { kind: 'elsewhere', deviceId: 'laptop', name: 'Tochi’s laptop', paused: false } },
  here: { label: 'This phone playing', now: { kind: 'here', paused: false } },
  tab: { label: 'Another tab playing', now: { kind: 'other_tab' } },
  carry: { label: 'The playing tab closed', now: { kind: 'carry_on' } },
  offline: { label: 'The laptop stopped answering', now: { kind: 'offline', deviceId: 'laptop', name: 'Tochi’s laptop' } },
  // devices.background_play: it said SelectaDJ went to the background there before it went quiet
  background: { label: 'The laptop went quiet in the background', now: { kind: 'offline', deviceId: 'laptop', name: 'Tochi’s laptop', background: true } },
  none: { label: 'Nothing playing', now: { kind: 'none' } },
};

function rowsFor(now: SpeakerNow) {
  return playOnRows({ now, situation, thisDeviceId: 'phone', here: 'This phone', playableHere: true, musicHere: true, serverNow: NOW });
}

function NotesDemo() {
  useStatusLine(true);
  return (
    <div className="shell" data-mode="cloud" style={{ position: 'relative', minHeight: 360, display: 'block', border: '1px solid var(--border)' }}>
      <div className="content" style={{ marginLeft: 0 }}>
        <header className="context-bar" style={{ position: 'sticky', top: 0 }}>
          <nav className="crumbs" aria-label="Breadcrumb"><ol><li><span aria-current="page">Library</span></li></ol></nav>
          <div className="context-status"><div className="status-chips">
            <StatusNotes />
            <div className="cloud-import-chip up-chip banner" data-tone="info"><p className="up-chip-words"><b>Uploading 3 of 10 songs</b> <span>about 2 minutes left</span></p><button type="button" className="quiet">Stop</button><button type="button" className="quiet">View</button></div>
          </div></div>
        </header>
        <div className="shell-banners">
          <NoticeStack line
            playback={<>
              <p className="asked-to-play" role="status"><span className="asked-to-play-words">Tochi’s laptop asked to play here. Press Play to allow sound from this tab.</span><button className="primary">Play</button><button>Not now</button></p>
              <div className="connection-banner" role="status"><p className="connection-banner-words">SelectaDJ’s service isn’t answering. Trying again in 8 s.</p><button className="quiet">Try now</button></div>
            </>}
            info={<p className="cloud-stream-note" role="status">Live updates are paused on this network, so this page checks for changes every few seconds.</p>}
          />
        </div>
        <main className="page" id="main"><h1 className="display small">Library</h1><p>The page starts here and stays here: the notices float over it.</p><p>Second paragraph of the page.</p></main>
      </div>
    </div>
  );
}

export function SpeakerGallery() {
  const [sheet, setSheet] = useState<string | null>(params.get('sheet'));
  const asking: AskState = sheet === 'asking' ? { phase: 'needs_gesture', device: 'Tochi’s laptop', deviceId: 'laptop' } : null;
  const state = STATES[sheet === 'asking' ? 'none' : sheet ?? 'remote'] ?? STATES.remote;
  useEffect(() => { document.documentElement.dataset.cloud = 'on'; }, []);
  return (
    <main style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 'var(--space-5)', padding: 'var(--space-4)', maxWidth: 1100, marginInline: 'auto' }}>
      <h1>Where the music plays</h1>
      <section aria-label="The control in the mini player">
        <h2>In the mini player</h2>
        <div className="shell" data-mode="cloud" style={{ minHeight: 0, display: 'block' }}>
          {Object.entries(STATES).map(([key, { now, label }]) => {
            const words = chipWords(now, 'This phone');
            return (
              <div key={key} style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 'var(--space-3)', marginBottom: 'var(--space-2)' }}>
                <span style={{ flex: '1 1 160px', maxWidth: 220, color: 'var(--text-soft)' }}>{label}</span>
                <div className="mini-note">{words && <SpeakerChip words={words} variant="mini" open={false} underWay={musicUnderWay(now)} onOpen={() => setSheet(key)} />}</div>
              </div>
            );
          })}
        </div>
      </section>
      <section aria-label="The line on Listen">
        <h2>On Listen</h2>
        {Object.entries(STATES).map(([key, { now }]) => {
          const words = chipWords(now, 'This phone');
          return words && <SpeakerChip key={key} words={words} variant="page" open={false} underWay={musicUnderWay(now)} onOpen={() => setSheet(key)} />;
        })}
      </section>
      {params.get('notes') === '1' && <section aria-label="Notices"><h2>Notices that never move the page</h2><NotesDemo /></section>}
      {sheet && (
        <PlayOnSheet list={rowsFor(state.now)} words={chipWords(state.now, 'This phone')} underWay={musicUnderWay(state.now)} asking={asking} startingHere={false}
          hereKind="phone" hereWarning="On iPhone, keep SelectaDJ open with the screen on while it plays." devicesPath={null} onPress={() => undefined} onClose={() => setSheet(null)} />
      )}
      <Toaster />
      <LiveRegion />
    </main>
  );
}
