// The privacy notice, as a DRAFT pending legal review (ADR-0412, SC-0412-01). It is shown only
// behind the off-by-default `cloud.privacy_notice_draft` flag so the owner and a privacy adviser
// can read it in place. Nothing here is published: the owner and an adviser rewrite and approve
// it, register with the ICO, and only then is a notice published. Facts come from
// docs/saas/12-security-privacy-legal.md sections 12.2 and 12.4; check each one before publishing.
//
// Square brackets hold a point only the owner or the adviser can settle (an address, a number, a
// provider's reply, a period no job enforces). PrivacyNoticeDraft.tsx shows each as a marked
// "To confirm" note, never as part of a sentence, and its test fails if the flag is ever on by
// default while one is left.

export const DRAFT_BANNER = 'Draft pending legal review. This notice is not published and is not in force.';

export type NoticeSection = { heading: string; paragraphs: string[] };

export const PRIVACY_NOTICE_DRAFT: NoticeSection[] = [
  {
    heading: 'Who we are',
    paragraphs: [
      'SelectaDJ is a REX Technologies product, and SelectaDJ Cloud is run by REX Technologies [registered address, to be confirmed; company number, to be confirmed]. REX Technologies is the controller of the personal data described here. Contact: [privacy contact, to be confirmed].',
    ],
  },
  {
    heading: 'What we hold and why',
    paragraphs: [
      'Your account: email address, sign-in sessions and the devices you have signed in on, to run your account (contract).',
      'Music you upload: the files and what SelectaDJ works out from them (tempo, key, sections, playback files and transitions), to provide the service you asked for (contract). Your files are private to your workspace and are never shared.',
      'Music you connect from a device: the audio stays on that device and is never uploaded. Your account keeps each song’s details (title, artist, album, genre, year, length and file format); the measurements your device makes of it: tempo, beats, key, sections and loudness, and bar-by-bar numbers for its harmony (chroma), tone colour (MFCC), drum pattern and swing, voice, brightness and bass; a fingerprint of the file (its SHA-256 hash) so the same song is recognised on your other devices; and which of your devices holds it. For each transition your device makes, the account keeps the two songs, how they were mixed, the checks the transition passed, its length and a hash of the clip, never the clip itself. File names, folders and the audio itself are not kept (contract). A file’s hash is the same for everyone who has the same file, so we use it only to recognise your songs and, for files uploaded to your cloud library, to reuse measurements and transitions already worked out from the same file; never to find out who else holds a recording.',
      'Your taste: the songs you mark as favourites and, unless you switch listening off in Settings, which songs you heard to the end or skipped in their first 30 seconds and how long they played, so your mixes lean your way (contract). With it off nothing more is saved and mixes stop using what was.',
      'Billing: your plan and payment status; card details are held by Stripe, not by us (contract and legal obligation).',
      'Lucy: the messages you send, sent to Lucy’s AI provider (Anthropic) with what she needs to answer: song titles, artists, albums and lengths, the names and songs of your mixes, the names you gave your devices, which of them are open, how many songs each holds and what is playing, and the songs waiting in a room you have open. Lyric snippets and a listening summary are sent only if you turn them on (contract, and consent for the optional parts). File names and folders are never sent. None of it is used to train models.',
      'Rooms guests: a random guest id, a hashed IP address, the nickname shown in the room, and the requests, votes, loves for a song or a blend, votes in a round, the dedication line chosen from a list and the direction they tap for the music (kept in memory for ten minutes), to run the room for its host (legitimate interests). There is no free text. When a room ends its host keeps a summary in numbers that holds no guest id and no nickname. If the host chooses to let guests’ reactions teach their mixes, the room’s loves also shape the host’s own mixes, as counts that hold no guest id and no nickname.',
      'Your first room: on a plan without Rooms you may host one room free. We keep one record that your workspace has had it, with your user id and a keyed hash of your verified email address, so the same person is not given a second (legitimate interests: preventing abuse). It is deleted with your account.',
      'Survey answers: if you choose to answer a short survey about SelectaDJ, we keep what you answered, the plan you were on and the date, with your account, to decide what to build next (legitimate interests). Answering is optional. Your answers are kept for up to 2 years, are in Download my data, and are deleted with your account.',
      'Security records: an audit log of sign-ins and changes that holds random ids, never names, emails or content (legitimate interests: keeping accounts safe).',
    ],
  },
  {
    heading: 'How long we keep it',
    paragraphs: [
      'Original files: until you delete them [to be confirmed: the design also says 12 months after a lapsed account stays over its storage limit, with warnings 60, 30 and 7 days first; the job that does it (billing.lapsed_originals) is built and switched off, and this may say so only once it is on].',
      'Details of music on a device: until you remove the song or delete your account.',
      'What you play and skip: 90 days. Favourite songs: until you take the heart off or delete your account.',
      'Derived data (playback files, transitions, analysis): removed when space is needed and made again on demand.',
      'Exports: for the time your plan states. Lucy conversations: until you delete them [to be confirmed: the design says 24 months without use as well; the job that does it (lucy.conversation_retention) is built and switched off, and this may say so only once it is on].',
      'Rooms guest data: 30 days after the room ends; the room’s summary in numbers stays with its host. The record of a free first room: until the account is deleted. Deleted accounts: recoverable for 30 days, then erased, and gone from every backup within 60 days.',
      'Audit records: 2 years. Database backups: nightly copies kept for 35 days [to be confirmed: the design notes say 30 days, the backup setup keeps 35]. A list of the ids of deleted items is kept so a restored backup cannot bring them back; it holds no content.',
    ],
  },
  {
    heading: 'Who processes it for us',
    paragraphs: [
      'Cloudflare (storage and delivery), Render (servers and database), Modal (audio processing), Anthropic (Lucy), Stripe (payments), WorkOS (sign-in), Sentry and Grafana (errors and monitoring) and our email provider [to be confirmed], each under a data processing agreement.',
      'Lyrics lookup: when lyrics are on, the artist, title, album and length of a song are sent to LRCLIB, a public lyrics database, to find its synced lyrics. Nothing else about you or your files is sent [to be confirmed once LRCLIB’s operators reply].',
      'Covers and song details: where this is switched on, the artist, title, album and length of a song with no cover are sent to MusicBrainz and the Cover Art Archive, public music databases, to find its release and cover. Nothing else about you or your files is sent [to be confirmed once the terms of both are cleared].',
      'Some are in the United States. Transfers rely on the UK Extension to the EU-US Data Privacy Framework where the provider is certified, otherwise the UK International Data Transfer Agreement or Addendum. We choose EU regions where offered.',
    ],
  },
  {
    heading: 'Cookies',
    paragraphs: ['Only strictly necessary cookies: your sign-in session and protection against forged requests. No advertising or tracking cookies.'],
  },
  {
    heading: 'Your rights',
    paragraphs: [
      'You can download a copy of your data (Download my data), delete songs or your whole account, and ask us to correct or stop using your data. We answer within one month.',
      'You can complain to the Information Commissioner\'s Office (ico.org.uk). ICO registration number: [to be added once registered].',
    ],
  },
];
