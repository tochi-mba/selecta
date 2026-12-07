import { countOf } from '../../ui/format';
// S1 onboarding copy (ADR-0453 D6, D15). Plain words, no blame, no exclamation marks,
// says what happens, when and what to do. Manager-facing only: the kiosk, guest and display
// bundles never import this module.

export const BUSINESS_COPY = {
  orgName: 'Business name',
  country: 'Country',
  billingEmail: 'Billing email',
  vat: 'VAT number (optional)',
  vatHelp: 'For EU businesses with a valid VAT number, VAT is reverse charged.',
  po: 'PO number (optional)',
  poHelp: 'Shown on every invoice.',
  needOrgName: 'Enter the business name',
  needEmail: 'Enter a billing email',
  badVat: (country: string) => `That doesn't look like a ${country} VAT number. Check it, or leave it empty`,
  paymentsDown: 'Card payments are unavailable right now. You can carry on and add the card later',
  paymentsDownNote: 'Music will not start in the venue until the card is added.',
  cardNote: 'Your card is added through Stripe Checkout. You are not charged until the trial ends.',
  pilotFree: (date: string) => `Pilot: free until ${date}`,
  pilotSkip: 'REX Technologies set up your business details for the pilot, so there is nothing to do here.',
} as const;

export const STEP_COPY = {
  business: { title: 'Business details', why: 'Your business name and billing email go on every invoice.' },
  venue: { title: 'Add a venue', why: 'A venue is a place with its own address, time zone and opening hours.' },
  hours: { title: 'Opening hours', why: 'Music starts by itself when you open and fades out when you close.' },
  zones: { title: 'Zones', why: 'A zone is an area with its own speaker, like the bar or the terrace.' },
  licence: { title: 'Music licence', why: 'Playing music in public needs a licence, so no zone plays until it is confirmed.' },
  music: { title: 'Your music', why: 'SelectaDJ mixes from the music your business adds here.' },
  pair: { title: 'Pair a player', why: 'The player is the device in the venue that plays the music.' },
  service: { title: 'First scheduled service', why: 'Pick how the day should feel and the music follows it by itself.' },
} as const;

export const SETUP_COPY = {
  title: 'Set up SelectaDJ for Business',
  checklist: 'Setup steps',
  stepOf: (at: number, total: number) => `Step ${at} of ${total}`,
  done: 'Done',
  skipped: 'Skipped',
  current: 'Now',
  todo: 'To do',
  continue: 'Continue',
  saving: 'Saving',
  skip: 'Skip for now',
  skippedNote: 'You skipped this step. It stays on the list until it is done.',
  offline: "You're offline. We'll save this when you're back",
  waiting: 'Waiting for the network',
  saveFailed: "That didn't save. Check your connection and try again.",
  setupDone: 'Setup done',
  loading: 'Loading this step',
  noVenueYet: 'Add a venue first. Step 2 takes a minute.',
  goVenue: 'Go to Add a venue',
  readOnly: 'Update payment to make changes',
} as const;

export const VENUE_COPY = {
  name: 'Venue name',
  needName: 'Enter the venue name',
  lookup: 'Find the address',
  lookupHelp: 'Type the street and town, then pick the address.',
  lookupNone: 'No address matches. Type it in below instead.',
  lookupDown: "Address lookup isn't working right now. Type the address instead",
  line1: 'Street address',
  city: 'Town or city',
  postcode: 'Postcode',
  needAddress: 'Enter the street address and town',
  timeZone: 'Time zone',
  timeZoneHelp: 'Opening hours and schedules use this time zone.',
  phone: 'Phone (optional)',
  phoneHelp: 'Shown to your team when the venue needs a call.',
  save: 'Save venue',
  saved: 'Venue saved',
  trialOneVenue: 'The trial covers one venue. Add more when you subscribe',
  moreLater: 'You can add more venues from Venues once setup is done.',
  addAnother: 'Add another venue',
} as const;

export const HOURS_COPY = {
  grid: 'Opening hours for each day',
  day: 'Day',
  open: 'Opens',
  close: 'Closes',
  isOpen: 'Open',
  closedDay: 'Closed',
  copyAll: 'Copy to every day',
  copyWeekdays: 'Copy to Monday to Friday',
  copied: (day: string) => `Copied ${day}'s hours`,
  holidays: 'Holiday closures',
  holidaysEmpty: 'No holidays added. Add the days you close, like 25 December.',
  holidayDate: 'Date',
  holidayLabel: 'Name (optional)',
  addHoliday: 'Add holiday',
  removeHoliday: (date: string) => `Remove ${date}`,
  holidayClosed: 'Closed all day',
  needDate: 'Choose a date',
  preview: 'In plain words',
  closedAll: 'Closed every day. Music will not start by itself.',
  save: 'Save hours',
  needOpen: 'Open at least one day so the music can start by itself',
} as const;

export const ZONE_COPY = {
  list: 'Zones in this venue',
  empty: 'No zones yet. Most venues start with one called Bar.',
  newName: 'Zone name',
  add: 'Add zone',
  rename: (name: string) => `Rename ${name}`,
  saveName: 'Save name',
  needName: 'Enter a zone name',
  included: 'Included in your plan',
  extra: (price: string) => `Adding another zone costs ${price} a month`,
  extraAdded: (price: string) => `Extra zone, ${price} a month`,
  pilotCovers: (count: number) => `Your pilot covers ${countOf(count, 'zone')}. Ask REX Technologies for more`,
  pilotLeft: (left: number, count: number) => `Your pilot covers ${countOf(count, 'zone')}. ${left} left`,
  trialOneZone: 'The trial covers one zone. Add more when you subscribe',
} as const;

export const LICENCE_COPY = {
  kind: 'Licence',
  tml: 'TheMusicLicence (PPL PRS)',
  other: 'Another licence',
  otherName: 'Licence name',
  number: 'Licence number',
  expires: 'Ends on',
  rights: 'This venue holds the rights to play its music in public, and I can show the licence if asked.',
  save: 'Confirm licence',
  noPlayUntil: 'No zone in this venue plays music until the licence is confirmed.',
  needNumber: 'Enter the licence number',
  needOtherName: 'Enter the name of the licence',
  needDate: 'Enter the date the licence ends',
  past: 'This date has passed. Enter your current licence',
  soon: (date: string) => `This licence ends on ${date}. We'll remind you 30, 14 and 3 days before`,
  needRights: 'Tick the box to confirm the venue holds the rights',
  confirmed: (date: string) => `Licence confirmed until ${date}`,
} as const;

export const MUSIC_COPY = {
  intro: 'Add music to the business library before the first service.',
  libraryLink: 'Open the business library',
} as const;

export const PAIR_COPY = {
  how: 'On the player, open app.selectadj.app/kiosk. It shows a code. Type the code shown on the player here.',
  code: 'Code shown on the player',
  codeHelp: '6 letters and numbers.',
  badCode: 'Enter the 6 letters and numbers shown on the player',
  zone: 'Zone this player is for',
  name: 'Player name',
  pair: 'Pair player',
  pairing: 'Pairing',
  failed: "That code didn't work. Check the code on the player and try again. Codes last 10 minutes.",
  waiting: (name: string) => `${name} paired. Waiting for it to say it's ready`,
  ready: (name: string) => `${name} paired and ready`,
  guide: 'Kiosk setup guide',
  guideHelp: 'How to turn on autoplay, keep the screen awake and start after a power cut.',
  devices: 'Players that work',
  miniPc: 'Mini PC',
  tvBox: 'Android TV box',
  tablet: 'Tablet',
  noZones: 'Add a zone first, so the player knows where it plays.',
  // T-20261129-50ea: the code the player showed has run out, or another phone used it first
  expired: 'That code has run out or was already used. The player shows a new one every 10 minutes: type the one on its screen now.',
  fromPlayer: 'The code from the player is filled in. Choose the zone, then pair.',
} as const;

/** T-20261129-50ea: the page a player's QR opens (/pair?code=), which finds the venue to pair at. */
export const PAIR_START_COPY = {
  title: 'Pair a player',
  finding: 'Finding your venues…',
  choose: 'Which venue is this player for?',
  none: 'None of your organisations has a venue to pair a player at. Add a venue first, or ask an owner or manager to pair it.',
  failed: 'Your venues could not be read just now. Check your connection and try again.',
  badCode: 'The code in this link is not a whole player code. Type the code shown on the player instead.',
  home: 'Go to your own SelectaDJ',
} as const;

export const KIOSK_GUIDE_URL = '/help/kiosk-setup';

export const SERVICE_COPY = {
  templates: 'Starting point',
  bar: (zone: string) => `${zone} schedule`,
  summary: (zone: string, when: string, time: string, daypart: string) => `${zone} starts by itself ${when} at ${time} with ${daypart}`,
  noHours: 'Add opening hours so the music knows when to start.',
  noLicence: (zone: string) => `${zone} won't start by itself until the music licence is confirmed.`,
  noPlayer: (zone: string) => `${zone} won't start by itself until a player is paired.`,
  test: 'Play a test now',
  testing: 'Starting a test',
  testOk: (zone: string) => `The ${zone} player accepted the test. You should hear it now.`,
  testFailed: (zone: string) => `The ${zone} player isn't playing yet. Check it's switched on and the code was right`,
  finish: 'Finish setup',
  today: 'today',
  on: (weekday: string) => `on ${weekday}`,
} as const;

export const DAYPART_COPY = {
  energy: { calm: 'Calm', steady: 'Steady', lifted: 'Lifted', peak: 'Peak' },
  now: 'Now',
  blocks: 'Blocks',
  name: 'Block name',
  starts: 'Starts',
  ends: 'Ends',
  energyLabel: 'Energy',
  boundary: (a: string, b: string) => `Change from ${a} to ${b}`,
  textEquivalent: (name: string, energy: string, from: string, to: string) => `${name}, ${energy}, ${from} to ${to}`,
  empty: 'No blocks yet. Pick a starting point.',
} as const;
