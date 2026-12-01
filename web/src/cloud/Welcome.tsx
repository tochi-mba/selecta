import { CSSProperties, RefObject, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { feelOn, onFeelChange } from '../feel/root';
import { BrandMark } from '../ui/BrandMark';
import { Icon, IconName } from '../ui/Icon';
import { BlendArt } from './BlendArt';
import { GateActions, GateButton, GateFoot } from './Gate';
import { TryBlend } from './try/TryBlend';
import { DotMatrixStage, usePlaybackFeed } from './welcome/DotMatrixStage';
import { useLandingFlags } from './welcome/landingFlags';
import { LucySandbox } from './welcome/LucySandbox';
import { Durability, PlansDual, PlansStrip, Promises } from './welcome/sections';

// The first page a signed-out visitor sees. It leads with the two jobs people hire SelectaDJ for
// (hosting the night, and making their own music feel new), lets them hear a blend of two of their
// own songs before any account, then says the steps, what SelectaDJ will not do, whose the files
// are, and what each plan costs. Nothing here is a screenshot, a quote or a countdown; every
// sentence is something the product does (docs/research/worth-paying-for.md, section 6).
//
// Each part added on top of the earlier page has its own flag, decided before anyone signs in
// (welcome/landingFlags.ts): with a flag off its part is not drawn and the page is as it was.
// Styles: styles/boot.css (.welcome), and with the feel system on, styles/feel-entry.css; the dot
// matrix behind the hero, Meet Lucy and the dual-track plans: welcome/landing.css.

type Card = { icon: IconName; title: string; detail: string };

/** The earlier three benefits, shown while `cloud.welcome_jobs` is off. */
const BENEFITS: Card[] = [
  { icon: 'music', title: 'Your own music', detail: 'Mixes are made from the songs on your devices. Your files stay where they are.' },
  { icon: 'thread', title: 'Seamless from start to finish', detail: 'SelectaDJ plans the order and every blend, then plays the whole set for you.' },
  { icon: 'request', title: 'Requests from the room', detail: 'Open a room and share its QR code. Guests ask for songs from their own phones.' },
];

/** The two jobs, then whose the music is (`cloud.welcome_jobs`; docs/research/worth-paying-for.md
 * section 5.4: the house party host and the collector of owned music). Rooms are Premium's, and
 * the card says so. */
const JOBS: Card[] = [
  { icon: 'users', title: 'Host the night without babysitting the laptop', detail: 'Choose a length and press Play. SelectaDJ plays the whole set, each song blended into the next. With Premium, guests ask for songs from their own phones and you stay in charge.' },
  { icon: 'thread', title: 'Make your own music feel new', detail: 'Songs you already own, lined up and blended into one another. See what is playing, what is next and each transition as it happens.' },
  { icon: 'music', title: 'Your own music', detail: 'Mixes are made from the songs on your devices. Your files stay where they are.' },
];

/** The same three steps the app itself shows once you are in (Connect music, Make a mix, Listen). */
const STEPS: { title: string; detail: string }[] = [
  { title: 'Connect your music', detail: 'Choose the folder your songs live in. They are read on your device and stay there.' },
  { title: 'Make a mix', detail: 'Choose a length and press Play. SelectaDJ lines up your songs and blends each one into the next.' },
  { title: 'Listen', detail: 'See what is playing, what is next and each transition as it happens.' },
];

/** The headline, a word at a time, so each word can arrive after the one before it. One word is
 * lit the way the sung word is on Listen. A screen reader hears one ordinary sentence. */
type Headline = { words: string[]; lit: number; lead: string };
const EARLIER: Headline = {
  words: ['Your', 'music,', 'mixed', 'seamlessly.'],
  lit: 3,
  lead: 'SelectaDJ plans and plays seamless DJ mixes from the music on your own devices. Guests can request songs from a room by QR code.',
};
const BY_JOB: Headline = {
  words: ['Host', 'the', 'night,', 'not', 'the', 'laptop.'],
  lit: 2,
  lead: 'SelectaDJ is an auto DJ for the music files you own. It lines up your songs, blends each one into the next and plays the whole set, so you can be at your own party. On a quiet night, it makes the music you already own feel new.',
};
const order = (index: number) => ({ '--i': index }) as CSSProperties;

/** Whether the feel system's motion is on, kept current as the flag or the motion choice change. */
function useFeelMotion(): boolean {
  return useSyncExternalStore(onFeelChange, () => feelOn('motion'), () => false);
}

/** On a phone, once the hero's two buttons have scrolled out of view, the same two buttons wait in
 * a bar at the foot of the screen, so the way in is never more than a thumb away. It only exists
 * while the hero's buttons cannot be seen, so there are never two visible sets at once. */
function useHeroButtonsGone(words: RefObject<HTMLDivElement | null>, wanted: boolean): boolean {
  const [gone, setGone] = useState(false);
  useEffect(() => {
    const buttons = words.current?.querySelector('.gate-actions');
    if (!wanted || !buttons || typeof IntersectionObserver === 'undefined') {
      setGone(false);
      return;
    }
    // only a scroll past the buttons counts: before the page has been scrolled to them they are
    // below the fold on no phone, so "not intersecting and above the screen" is the one signal
    const watcher = new IntersectionObserver(([entry]) => {
      if (entry) setGone(!entry.isIntersecting && entry.boundingClientRect.bottom < 0);
    });
    watcher.observe(buttons);
    return () => watcher.disconnect();
  }, [words, wanted]);
  return gone;
}

export function Welcome({ problem, onSignIn, onSignUp }: { problem: string | null; onSignIn: () => unknown; onSignUp: () => unknown }) {
  const moving = useFeelMotion();
  const on = useLandingFlags();
  const words = useRef<HTMLDivElement>(null);
  const hero = useRef<HTMLElement>(null);
  const playback = usePlaybackFeed();
  const docked = useHeroButtonsGone(words, true);
  const staged = on('cloud.welcome_stage');
  const byJob = on('cloud.welcome_jobs');
  const headline = byJob ? BY_JOB : EARLIER;
  const cards = byJob ? JOBS : BENEFITS;
  return (
    <main className="welcome">
      <header className="welcome-top">
        <p className="gate-brand" data-vt="brand-mark"><BrandMark className="small" /><span>SelectaDJ</span></p>
      </header>
      <section className="welcome-hero" aria-labelledby="welcome-title" ref={hero} data-stage={staged ? '' : undefined}>
        <div className="welcome-words" ref={words}>
          <h1 id="welcome-title">
            {headline.words.map((word, index) => (
              <span key={`${index}-${word}`}><span className={index === headline.lit ? 'welcome-word lit' : 'welcome-word'} style={order(index)}>{word}</span>{index < headline.words.length - 1 && ' '}</span>
            ))}
          </h1>
          <p className="welcome-lead">{headline.lead}</p>
          {problem && <p className="gate-problem" role="alert"><Icon name="warning" size="compact" />{problem}</p>}
          <GateActions>
            <GateButton kind="primary" working="Opening sign-in…" hold run={onSignIn}>Sign in</GateButton>
            <GateButton working="Opening sign-up…" hold run={onSignUp}>Create account</GateButton>
          </GateActions>
        </div>
        {staged ? <DotMatrixStage hero={hero} feed={playback} tryOn={on('cloud.try_blend')}><BlendArt /></DotMatrixStage> : <BlendArt />}
      </section>
      {on('cloud.try_blend') && <TryBlend onSignUp={onSignUp} onPlayback={staged ? playback.tell : undefined} />}
      {on('cloud.welcome_lucy') && <LucySandbox />}
      <ul className="welcome-benefits" aria-label="What SelectaDJ does">
        {cards.map((card, index) => (
          <li key={card.title} style={order(index)} data-lift="" data-glow="">
            <span className="welcome-benefit-icon"><Icon name={card.icon} /></span>
            <h2>{card.title}</h2>
            <p>{card.detail}</p>
          </li>
        ))}
      </ul>
      <section className="welcome-steps" aria-labelledby="welcome-steps-title">
        <h2 id="welcome-steps-title">From a folder of songs to a full set</h2>
        <ol data-stagger="">
          {STEPS.map((step, index) => (
            <li key={step.title} style={order(index)}>
              <span className="welcome-step-number" aria-hidden="true">{index + 1}</span>
              <h3>{step.title}</h3>
              <p>{step.detail}</p>
            </li>
          ))}
        </ol>
      </section>
      {on('cloud.welcome_promises') && <Promises />}
      {on('cloud.welcome_durability') && <Durability />}
      {on('cloud.welcome_prices') && (on('cloud.welcome_plans_dual')
        ? <PlansDual storage={on('cloud.welcome_storage_addons')} pass={on('cloud.welcome_party_pass')} />
        : <PlansStrip />)}
      <GateFoot />
      {docked && (
        <div className="welcome-dock" data-arrive={moving ? '' : undefined}>
          <GateActions>
            <GateButton kind="primary" working="Opening sign-in…" hold run={onSignIn}>Sign in</GateButton>
            <GateButton working="Opening sign-up…" hold run={onSignUp}>Create account</GateButton>
          </GateActions>
        </div>
      )}
    </main>
  );
}
