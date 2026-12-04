# DJ craft, part three: mashups, edits, ducking, tone, drops and exits (2026-12-03)

This builds on the owner's "Smooth DJ mix transitions" research and on [dj-craft.md](dj-craft.md),
[wordplay.md](wordplay.md), [technique-catalogue.md](technique-catalogue.md),
[transition-craft.md](transition-craft.md) and [transition-craft-2.md](transition-craft-2.md). It
does not repeat them. It records what two more passes over the web added (about 115 searches and
80 pages read), and what each finding asks of the engine.

Until now SelectaDJ shaped only the seams. Song bodies played untouched. The owner asked what else
the engine could do to the music. Six ideas came back, ranked by the owner's listening notes
(vocal rides and long beatmatched blends win; "too algorithmic", cold intros and reverb lose):
mashup sections, song edits, kick-keyed low-end ducking, a bass lift on drops, tone matching, and
new exits built from the song's own audio.

**Tags:** [S] study or primary source, [M] manual or specification, [P] working DJ, producer or
DJ school, [A] forum or anecdote, [derived] worked out from a source's numbers, [framework] a
proposed framework, not a tested result.

## 1. Mashups: one song's vocal over another song's beat

**What DJs do.** Blend tapes made the craft. On Ron G's tapes a smooth R&B vocal rides a hard
hip-hop drum bed, and the work is "nudging by milliseconds" ([Ron G, Blends 1](https://doremember.substack.com/p/ron-g-mixes-1-blends-1),
[Red Bull Music Academy on hip-hop acapellas](https://daily.redbullmusicacademy.com/2016/09/hip-hop-a-cappellas-feature)) [P].

**Why it works.** Brøvig-Hanssen and Harkins (2012) say a good mashup pairs contextual
incongruity (two songs that do not belong together) with musical congruity (they fit anyway) [S].
Boone's study of mashups (Music Theory Online, 2013) adds three habits. A basic mashup uses at
least a full verse or chorus. Two lead voices never sound together for long. Key shifts are small,
a half step ([MTO 13.19.3](https://mtosmt.org/issues/mto.13.19.3)) [S].

**DJ Earworm's rules.** Put everything in one key, whichever does least damage. Rap acapellas
dodge key altogether. Cycle two or three sections. Let a refrain repeat alone before layering.
Seed a snippet early in the mix ([Digital DJ Tips interview](https://www.digitaldjtips.com),
[Ethan Hein](https://ethanhein.substack.com/p/dj-earworm-on-the-art-of-the-mashup)) [P]. The
interview page path was cut off in our notes, so the first link goes to the site root.

**What research can score.**

- AutoMashUpper (Davies et al., ISMIR 2013) scores "mashability" per phrase from beat-synced
  chroma, rhythm and spectral balance [S].
- Gebhardt, Davies and Seeber (DAFx 2015) pick the pitch shift (up to 6 semitones, in 1/8
  semitone steps) that gives the least roughness, and find this beats matching key labels [S].
- AutoMashup (2025) found that generic audio embeddings (CLAP, MERT) do not predict mashup
  coherence: the correlation was 0.05 ([arXiv 2508.06516](https://arxiv.org/html/2508.06516)) [S].

**Limits to respect.**

- Vocals move 2 to 3 semitones naturally. Beyond that they turn chipmunk without formant
  correction [A].
- Rubber Band recommends its R3 engine with the formant-preserved option for vocals
  ([integration notes](https://breakfastquay.com/rubberband/integration.html)) [M].
- In a study of real DJ sets, DJs transposed 2.5% of tracks, and 94% of those by one semitone
  ([arXiv 2008.10267](https://arxiv.org/abs/2008.10267)) [S].
- Vocal stretch should stay within 4 to 5%, or be exactly 2:1 [P].
- An acapella gets a high-pass between 80 and 150 Hz and a short reverb. It is never played dry
  ([DJ TechTools, vocal mashups](https://djtechtools.com/2019/02/08/how-to-make-a-dj-edit-part-2-vocal-mashups)) [P].

## 2. Song edits: cutting the song itself

**What DJs do.** Moulton and Gibbons extended vamps and breaks and looped what worked on the
floor (Red Bull Music Academy) [P]. Tom Findlay keeps the opening 32 bars of groove, drops a
bridge or verse before he drops the groove, and warps only at crossovers (MusicRadar re-edit
feature) [P]. Joey Negro notes that some records only take off after six minutes, so an edit can
use the second half (Mixmag, "the art of the disco edit") [P].

**Pool conventions.** DJ record pools list the usual edits: an intro edit adds 8, 16 or 32 bars;
an outro edit adds 8 to 16; a quick edit runs 2 to 3 minutes. Extended breaks, repeated choruses
and long outros get cut ([Digital DJ Pool](https://digitaldjpool.com/blog/dj-edits-explained)) [P].

**Automatic edits.** A paper on automatic edit points (arXiv 2305.07347) gives the rules [S]:

- cut on downbeats only;
- need at least one bar of matching, repeated material on both sides of the cut;
- never jump into a section with the same label as the one just played;
- penalise backward jumps;
- search within 4 bars either way;
- a chord match on a single beat is not enough: it causes an audible jump.

Wenner (2013) retargets music to a new length by finding the least-cost path of jumps [S].

**How long to play a song.** In hip-hop the first chorus lands at about 30 seconds, 73% of songs
put a chorus right after the intro, and a verse runs about 44 seconds (Hit Songs Deconstructed)
[S]. Open-format DJs play a verse and a chorus, or two for a huge hit. They never mix out right
after a build, and they keep the sing-along third verse ([Digital DJ Tips](https://www.digitaldjtips.com),
Mixcloud DJ88) [P]. Vary play length on purpose [A]. The Digital DJ Tips article path (should DJs
play the whole track) was cut off in our notes, so that link goes to the site root.

## 3. Wordplay (recap of the extra findings)

This tightens [wordplay.md](wordplay.md); it does not replace it.

- Link by meaning, phrase, title or hook word, sample source, or a place theme. A bare shared
  word is not enough (Trayze, DJcity, Crossfader, Beyond the DJ Booth) [P].
- Serato's "Word Sync" automates exactly the bare same-word cut the owner dislikes [P]. The 3Style
  contest weights originality at 40% [P].
- The music must move on the word: a cut, a stop, a loop or a stem drop. The incoming word lands
  as the outgoing line finishes. Enter on beat 4 when the incoming song has a pickup [P].
- Budget: one wordplay moment per 15 to 20 minutes, never two in a row. "Wordplaying a set to
  death" loses the party [P].

## 4. Genre gaps: afrobeats, amapiano, R&B, radio

- **Afrobeats:** swing of 52 to 73%, songs of 2.5 to 3.5 minutes, short intros, quick echo-outs,
  EQ fades or drop mixes, and an overlap of 2 to 4 bars into a dembow groove [A].
- **Amapiano:** the log drum is the bassline, so never play two. Cue on beats-only intros.
  Elements change every 4 or 8 bars [P/A].
- **R&B:** Kaytranada keeps a swing under R&B vocals [P].
- No named afrobeats DJ documents the mechanics. This is still the biggest gap in our sources.

## 5. Creative exits

- **Backspin:** about four beats, starting from beat 4 of a phrase end, with the next track
  entering on the next 1. Use it for a tempo jump or a genre jump. More than once a set annoys
  people ([Thomann](https://www.thomann.de), DJ TechTools forum) [P/A].
- **Reverse cymbal or reverse reverb:** a reverse cymbal ends exactly on the bar. Reverse reverb
  goes right before a vocal phrase and lasts 1 to 2 bars ([Attack Magazine](https://www.attackmagazine.com)) [P].
- **Acapella out:** the outgoing vocal alone for 1 to 2 bars, then the next track slams in [P].
- **Tease:** 1 to 2 bars of the incoming hook, 8 to 16 bars early, in a vocal gap [P].
- **Drop-out:** 1 to 2 beats of silence before a sing-along hook [P].

The Thomann and Attack Magazine paths were not kept in our notes, so those links go to the site
roots.

## 6. Low-end ducking

- No DJ mixer or DJ app ships kick-keyed ducking. The DJM-V10 has a one-knob compressor.
  Serato has sidechain only in Studio [M].
- Production practice gives the numbers: attack under 10 ms, release 20 to 75 ms for a subtle
  effect, depth 2 to 4 dB, limited to roughly the 60 to 120 Hz band ([Sonarworks](https://www.sonarworks.com),
  [Sweetwater](https://www.sweetwater.com), [McDSP](https://www.mcdsp.com)) [P]. Deeper than 6 dB, or a release of a quarter note or
  more, reads as pumping [P].
- Two kicks near 55 Hz only add if they line up. An offset of 4.5 ms is a quarter cycle (90
  degrees), which gives +3 dB rather than +6. About 9 ms cancels [derived]. So overlapping lows
  need alignment within 1 to 2 ms, or no overlap at all.

## 7. Tone matching

- Pestana et al. (AES 2013) studied 772 number-one songs from 1950 to 2010. The spectrum falls
  about 5 dB per octave between 100 Hz and 4 kHz. The log-log slopes are -0.94 for pop, -1.03 for
  R&B, -0.75 for electronic and -0.81 for hip-hop (multiply by about 6 for dB per octave). Genres
  differ by more than 10 dB at the top end. Spectra have grown flatter over the decades
  ([AES 135 summary](https://joshreiss.github.io)) [S]. The summary page path was cut off in our
  notes, so the link goes to the host root.
- Listeners notice a band boost at 1 to 3 dB but only notice a notch at 7 to 10 dB. So prefer
  cuts [S].
- For gradual ramps, the total change in level matters more than the slope. About 3.5 dB over 2
  seconds is detectable at d' of 1 (Oberfeld 2014) [S].
- Ozone's Match EQ defaults to 10% amount with heavy smoothing [M].

## 8. Drops and levels

- A bass kill of 1 to 2 bars at the end of a 16-bar phrase is a lift. Eight bars is a tension
  builder. Cut; do not boost ([MusicRadar, EQ and filter tricks](https://www.musicradar.com)) [P].
- Mixer EQs top out at +6 dB [M].
- Sub bass under 30 Hz is wasted. Phone speakers roll off by about 100 Hz, so the bass is heard
  through its harmonics at 250 to 700 Hz [P].
- Equal-power crossfades are exact only for uncorrelated signals. Correlated lows need the Fink
  curve, w = sin(pi a / 2) / sqrt(1 + 2 r sin cos) (Fink, Holters and Zolzer, DAFx 2016) [S].
- Real DJ mixes keep their energy constant (Kim, Yang and Nam, DAFx 2022) [S].
- Short-term (3 s) loudness should stay within +1.5 LU of the louder deck (Manabe 2026) [framework].
- Platform targets: -14 LUFS (Spotify, SoundCloud, YouTube), -16 LUFS (Apple), and -1 dBTP true
  peak, or -2 dBTP if the song is louder [M].

The MusicRadar page path was cut off in our notes, so that link goes to the site root.

## 9. Stretch and stem quality

- Driedger, Muller and Ewert (2014) rated time stretching at 1.2 times, mean opinion score:
  elastique 4.13, an HPSS hybrid 3.85, the phase vocoder 2.89, WSOLA 2.44. WSOLA collapses on
  drums and is fine on a solo voice [S]. So browser WSOLA should stay within 3%. A split
  harmonic/percussive stretch is the cheap upgrade; that is a follow-up, not one of the six.
- Source separation quality (signal-to-distortion ratio): Spleeter vocals 6.86, Demucs v2 7.05,
  HT Demucs 9.0 overall [S]. The artifacts show when the vocal is solo or over a new beat. Hide
  them with an echo on mutes, by keeping some of the full mix, and with a high-pass [P].

## 10. Whole-mix quality

- Sets follow an arc: a ramp, a mountain or a wave. Allow one trough per 15 to 20 minutes and one
  or two signature moments per hour [P].
- Repeating a trick "loses its magic". No source gives a number [P].
- Complaints about Apple's AutoMix: it cuts the intros and outros of songs people know, pairs odd
  genres, and makes only one kind of switch [P]. Spotify's DJ: repetition [A].

## What this asks of the engine

Six features, in the order of the owner's suggestions:

1. **Mashup and acapella out** (flags `move.mashup`, `move.acapella_out`, both need stems).
   One whole section of A's vocal over B's own instrumental, entering on a section start and
   leaving into B's own vocal at B's hook. Accept a pairing only when at least two interaction
   checks pass. A voice gets a 120 Hz high-pass and a short wash. Only A's vocal is stretched, by
   at most 5% or exactly 2:1. A pitch move is chosen by least roughness, not by key label.
2. **Song edits** (flag `planner.song_edits`). Cuts on downbeats with at least a bar of matching
   material both sides, never into a section with the label just played, play lengths set by
   genre family, third-verse sing-alongs kept, play length varied across a window of songs.
3. **Kick-keyed low-end duck** (flag `render.low_duck`). A's low band dips 3.5 dB (6 at most) on
   each of B's kick hits, with a short hold and a quick release, only if the kick can be aligned
   within a couple of milliseconds; otherwise a hard swap on the downbeat.
4. **Drop lift** (flag `planner.drop_lift`). Kill the low band of the playing track before B's
   drop and restore it on the 1. A small lift only where headroom allows. Cut, never a big boost.
5. **Tone match** (flag `render.tone_match`). Measure the low and high tone of A's last bars and
   B's first bars. Correct by half the difference, mostly with cuts, and ramp back to flat.
6. **New exits** (flags `move.backspin`, `move.reverse_reverb`). A backspin for a tempo or genre
   jump, once an hour at most. A reverse reverb into B's first downbeat.

**Rules adopted across all six:**

- Flashy moves are at most 10 to 15% of transitions.
- No technique twice within three transitions.
- A mashup at most once per 20 to 30 minutes. A backspin at most once an hour.
- Every choice is triggered by a detected musical feature, never by chance alone.
- Browser WSOLA stays within 3%.
- Cut rather than boost, except where there is headroom.
- On this device nothing is rendered in the cloud: every feature must work fully in the browser.

## Gaps

- No listening test of any of the six against the owner's ears. Each ships behind a flag until the
  owner has heard a reel.
- No source documents afrobeats mixing mechanics.
- No source gives a number for how often a repeated trick starts to wear.
- Some pages were read only as search summaries or at their site root; open the originals before
  treating a number as a default.
