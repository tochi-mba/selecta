# Move variations: the best version of each move for each pair (2026-12-04)

The owner, on reel dj-craft-2: "yk how every dj uses like different backspins? every backspin isnt
exactly the same yk? use that philosophy for all moves. we should not only be using just the best
move but the best variation of that move. granular control".

This builds on [dj-craft-2.md](dj-craft-2.md), [dj-craft.md](dj-craft.md),
[technique-catalogue.md](technique-catalogue.md), [transition-craft.md](transition-craft.md) and
[transition-craft-2.md](transition-craft-2.md), and does not repeat them. It records how DJs vary
each move, what in the music decides the variation, and what SelectaDJ builds from that.

**Tags:** [S] study, [M] manual or specification, [P] working DJ, producer or DJ school, [A] forum
or anecdote, [derived] worked out from a source's numbers, [own] our default where no source gives
a number.

## 1. Why one shape per move sounds algorithmic

Until now each move had one shape. Some numbers already bent to the pair (`planner.move_shaping`:
the echo's time, the swap point, the filter's end points, the brake's length), but the craft moves
(backspin, vocals out, reverse swell) played the same way every time, and nothing ever weighed one
way of doing a move against another.

DJs never work like that. The same move changes with the moment: how fast the song is, how hard it
is hitting at the exit, whether a voice is finishing a line, what the next song lands on (a drop,
a chorus, a voice, an intro), and how big the jump between the two songs is. The owner's notes say
the same thing from the other side: call and response lost as "too algorithmic, not dependent on
the track variables" (reel 4), and phrase rolls "shouldnt be exactly the same, it should be
dependent on the actual tracks" (reel 3).

Two rules from the earlier research still hold and shape everything below:

- Every choice comes from a measured feature of the music, never from chance
  ([dj-craft-2.md](dj-craft-2.md), "Rules"). A variation that is the same for the same two songs
  at the same cue is also what device mode needs: it fetches a script later by its place in a
  ranked list, so the script must come out the same.
- Surprise belongs in the move and its variation, never in the beat, the phrase or the bass
  ([transition-craft.md](transition-craft.md)). A variation never leaves a hole: "a nanosecond of
  silence can be heard" (owner, reel dj-craft-1, clip 06).

## 2. Move by move

### Backspin

**How DJs vary it.**

- A half spin is caught before the record runs down; a full spin is left to unwind. Both are timed
  to the start of the next song, and the half spin is often paired with an echo
  ([zZounds](https://blog.zzounds.com/2020/01/10/improve-your-mix-with-a-well-placed-backspin/)) [P].
- The speed of the throw changes the sound, from a rip to a slow rewind: "pulling back on it at
  varying speeds" ([Wikipedia, Back spinning](https://en.wikipedia.org/wiki/Back_spinning)) [A].
- Controllers ship a length setting: Pioneer's DDJ-200 offers Short, Normal and Long backspins
  ([manual, p. 40](https://manualsdir.com/manuals/857080/pioneer-dj-ddj-200-smdj-controller-for-wedj-and-rekordbox.html?page=40)) [M].
- A full backspin is the classic way into a different genre or tempo (zZounds) [P]; DJs tire of
  it fast, "horrible if I hear a DJ do it more than once in a set"
  ([DJ TechTools forum](https://forum.djtechtools.com/t/backspinning-to-drop-in-a-track/23606)) [A].
- The catalogue's spin is 1 to 2 beats from about ten times speed, decaying
  ([technique-catalogue.md](technique-catalogue.md)); dj-craft-2 found "about 4 beats" in one
  tutorial. Sources disagree, which is itself the point: the length is a choice.

**What decides it.** A fast song into a drop at equal or higher energy wants a short, hard rip
that keeps the momentum. A big jump (a tempo gap of 15% or more, or a change of genre family) into
a calmer song wants a longer spin that clears the air. A song ending on a voice, or falling in
energy, wants the hand to drag the record first and throw it gently, so the reversed voice can be
heard. When the next song's singer starts a beat before its downbeat (a pickup), the spin can end
a beat early and land on the pickup, so the line arrives whole.

**What we build.** Spin length 1/2, 1 (today) or 2 beats; throw 2, 3 (today) or 5 times real
speed on average; a hand drag over the first 30% of the spin (new in both engines); landing on the
next 1 (today) or on B's pickup. [own] grid, from the ranges above.

### Vinyl brake

**How DJs vary it.**

- The brake's stop time is a setting, not a fixed sound: Serato and Rane set it with a slider,
  rekordbox in preferences, and Traktor users map it themselves
  ([Rane FOUR](https://support.rane.com/en/support/solutions/articles/69000837326-rane-four-how-to-adjust-the-start-stop-time) [M],
  [Native Instruments forum](https://community.native-instruments.com/discussion/32899/where-is-vinyl-brake-in-traktor) [A]).
- Crossfader uses it to wind a loop down into the next drop, at different release speeds
  ([vinyl brake tricks](https://wearecrossfader.co.uk/blog/vinyl-brake-tricks-did-you-know/)) [P].
- Faster music needs a shorter brake to stay legible
  ([Mixgraph](https://www.mixgraph.io/glossary/brake)) [P].

**What decides it.** Tempo sets the length in beats (aim for about half a second to a second and
a half [own]). A song ending its outro, or falling in energy, can take a long power-down with a
darker filter; a brake straight into a drop is short and sharp, like a hand on the platter.

**What we build.** Length 1, 2 or 4 beats (shaping's 1 to 2 by tempo is the standard); stop curve
"motor off" (today: speed falls as 1 - 0.92u^2), "hand stop" (an even, sharper fall) or "slow
motor" (holds, then falls late), new in both engines; the closing low-pass ends at 1.2 kHz (today)
or 500 Hz.

### Reverse swell (reverse reverb)

**How producers vary it.**

- Length runs from a single reversed hit to two or four bars; set it from the landing and shorten
  or lower it if it swallows the first word
  ([Splice](https://splice.com/blog/what-is-reverse-reverb/),
  [Produce Like A Pro](https://producelikeapro.com/blog/reverse-reverb/)) [P].
- A reversed kick placed on the beat before a drop, ending as the drop's first kick begins, is the
  tight version ([MusicRadar](https://www.musicradar.com/how-to/4-ways-to-maximise-the-impact-of-your-drop-with-crashes-and-fx)) [P].
- The last transient of the swell lines up with the first transient of the line it leads into
  ([MusicTech](https://www.musictech.net/tutorials/technique-week-using-reverb-swells/)) [P].

**What decides it.** What B lands on: a kick-heavy drop wants a short, dark reversed hit; a voice
on the landing wants a longer, airier swell made from more of B. A bright B suits an airy room.
At a slow tempo a bar is longer than the two seconds the swell may take, so it rises over half a
bar. A dense, loud A has to make more room for the swell to be heard.

**What we build.** Rise over half a bar or about a bar (today); the reversed source is B's first
half beat, one beat (today) or two beats; tone dark, standard or airy (room damping and its
return's high-pass); A's mids and highs eased to 0.7 and 0.6 (today) or 0.5 and 0.4. All of these
are settings the engines already read.

### Vocals out (acapella out)

**How DJs vary it.**

- The voice alone bridges the two songs, "glue" for the transition, and the next song has to be
  running in time with it, often within four beats, where the acapella repeats itself
  ([Digital DJ Tips](https://www.digitaldjtips.com/how-to-dj-with-acapellas/)) [P].
- High-energy sets slam the next song in straight from the voice
  ([Crossfader, 12 high energy transitions](https://wearecrossfader.co.uk/blog/12-high-energy-dj-transitions/)) [P].
- The voice alone needs a high-pass and a short room, never dry ([dj-craft-2.md](dj-craft-2.md)).
- The owner wanted the drop to the voice "a tad bit smoother" (reel dj-craft-1, clip 04).

**What decides it.** Where A's last sung line starts: the voice alone should carry a whole line,
so its length (half a bar, a bar or two bars, at most four seconds) follows the lyric. How B
lands: into a drop or chorus at higher energy, the band can stop dead on the beat; into something
calm, the band filters away. When B's own voice waits two beats or more, A's last word can ring
into an echo under B.

**What we build.** Voice alone for half a bar, a bar or two bars; the band falls over half a beat
(today), filters away over a beat, or stops dead on the beat; A's voice eases out under B (today)
or its last word rings into an echo.

### Echo out

**How DJs vary it.**

- A one-beat echo with the depth turned right up, the next song's tempo tapped in, and a strong
  beat in the next song to land on
  ([Digital DJ Tips](https://www.digitaldjtips.com/?p=2799776)) [P].
- A half-beat echo at 50% mix is the usual starting setting for a tempo change
  ([Bach to Rock](https://www.bachtorock.com/?p=2145)) [P]; a quarter or eighth note, tempo
  synced, never unsynced ([Mixgraph](https://www.mixgraph.io/glossary/echo-out)) [P].
- Delay units offer 1/32 to 1/1 with dotted and triplet values
  ([Roland SP-404mk2](https://static.roland.com/manuals/sp-404mk2_reference_v114/eng/17805548.html)) [M].

**What decides it.** Tempo sets the time: half a beat at 140 BPM and up, one or two beats under
95 [own], dotted where B leaves room for a bouncing tail. How soon B's voice comes sets the tail's
length. A's last word, when it ends in the last bar, is what to send. A heavy B sub wants a thin
return; a bright A wants darker repeats, like tape.

**What we build.** Time 1/2, 3/4, 1 or 2 beats; tail short, shaped (today) or long; send the last
beat (today), the last half bar or A's last word; colour standard, thin (return at 650 Hz) or dark
(repeats damped above 3.2 kHz).

### Delay throw

**How it varies.** The throw catches the last word of a phrase, usually at 1/4 or 1/8 notes,
dotted for bounce, with only a few audible repeats
([Puremix, Chris Lord-Alge](https://www.puremix.com/blog/chris-lord-alge-delay-throw-vocals),
[Nail The Mix](https://nailthemix.com/how-to-use-delay-on-vocals)) [P].

**What decides it.** Tempo, how soon B sings, and the word itself: a short word suits a dotted
time and more repeats, a long held word a straight beat and fewer.

**What we build.** Time 1/2, 3/4 or 1 beat; few, shaped (today) or many repeats; the last word
(today) or the last two words.

### Reverb wash

**How it varies.** Reverb over the end of a section, let decay, the next song in at another tempo
([technique-catalogue.md](technique-catalogue.md)); four to eight bars of rising send before a drop
in production practice ([MusicRadar](https://www.musicradar.com/how-to/4-ways-to-maximise-the-impact-of-your-drop-with-crashes-and-fx)) [P].
No source gives a decay in seconds. The owner disliked reverb on reel 1, so the variations stay
modest.

**What decides it.** A bigger jump or falling energy suits a hall and a longer send; B singing
soon wants a small room; a bright A wants a darker room. On reel move-variations-2 (2026-12-04)
the owner rated a big hall good and a small room washing only the last beat, brighter, bad, so
the small room, the one-beat send and the brighter room were taken out: a wash before a voice
keeps the shaped size, whose decay already shortens for B's vocal room.

**What we build.** Room size 1.0 s, shaped (today) or 2.6 s; send the last beat, the last two
beats (today) or the last bar; damping 0.3, 0.45 (today) or 0.6.

### Filter sweep

**How DJs vary it.**

- A high-pass builds tension, a low-pass "retires" a track into darkness; the incoming track can
  also arrive high-passed, highs first, bass restored as it opens
  ([MusicRadar](https://www.musicradar.com/news/eq-and-filter-tricks-for-djs),
  [MusicRadar, filtered transition](https://www.musicradar.com/tuition/tech/how-to-make-a-filtered-dance-music-transition-216375)) [P].
- Sweep lengths of 8 to 16 bars, slower for builds and quicker for punch; resonance adds a sharper,
  whistly edge but can turn harsh (same sources) [P].

**What decides it.** Energy direction: into a higher-energy B, A thins away; into a calmer B, A
darkens away. A singing over the overlap: hold the sweep late so A's voice rides B's beat longer,
which is exactly what the owner asked for on reel 2 ("the prev vocals didnt ride the beat of the
next song long enough", clip 16). A dark intro on B: filter only A, since a low-pass on an already
dark intro hides it.

**What we build.** Direction thin away (today) or darken away; the sweep over the whole overlap
(today) or late; both songs filtered (today) or only A. Resonance is left out: both engines use
fixed-Q filters, and a resonant sweep needs a new filter in both.

### Bass swap blend

**How DJs vary it.**

- The swap sits on a phrase line, traded over 8 to 16 bars or a whole phrase; long blends of 16
  to 32 bars suit house and techno, short ones are a fallback
  ([Crossfader, house](https://wearecrossfader.co.uk/blog/3-ways-to-mix-house-music/),
  [Crossfader, techno](https://wearecrossfader.co.uk/blog/mix-like-a-techno-dj-3-ways-to-mix-techno/),
  [Digital DJ Tips](https://www.digitaldjtips.com/why-your-dj-mixes-sound-muddy/)) [P].
- One beginner guide drills the same transition with an instant swap, a two-beat swap, a
  four-beat swap and no EQ at all, because each sounds different (seen in a search summary; the
  page was not recorded, so treat it as unsourced) [A].
- Highs come in first, then mids, then bass on the phrase change
  ([transition-craft-2.md](transition-craft-2.md), lines 38 to 43).

**What decides it.** When B's chorus or drop lands on the swap with the energy rising and both
songs sub-heavy, A's bass can leave two beats early so B's lands on the one like a drop. Trance
and progressive pairs with light subs and a steady grid suit a slow trade over two or four bars.
Long overlaps into a dense, bright B suit highs first. Pairs with one drummer keep the standard,
since they already trade the highs on the line.

**What we build.** Swap on the line (today), bass gap, or slow trade; entry full fade (today) or
highs first.

### Kick duck and tone match

**Kick duck.** A dip of 2 to 4 dB, attack under 10 ms, release of 20 to 75 ms; deeper than 6 dB or
slower than a quarter note reads as pumping ([dj-craft-2.md](dj-craft-2.md),
[DJ Mag](https://djmag.com/longreads/beginner-guide-sidechaining-production-emma),
[Ableton](https://www.ableton.com/en/blog/sidechain-compression-part-2-common-and-uncommon-uses/)) [P].
Two heavy subs need the deeper dip; light ones the shallower. At 140 BPM and up a sixteenth note is
already short, so the release halves. We build 2.5, 3.5 (today) or 5 dB, and a release of a
sixteenth (today) or a thirty-second.

**Tone match.** Correct half the tone difference, mostly with cuts ([dj-craft-2.md](dj-craft-2.md)).
A small difference needs less; a large one, or a change of genre family (spectra differ by more
than 10 dB at the top between genres), needs more. We build 0.35, 0.5 (today) or 0.65 of the gap.

### Filter drop, loop roll, drop swap

**Filter drop.** A bass kill of 1 to 2 bars at a 16-bar phrase end lifts; 8 bars builds tension
([dj-craft-2.md](dj-craft-2.md)). An 8-bar phrase end with no voice and a big lift into B can take
a 4-bar build with a higher top end; a bright or sung A goes without the mid and high lift, which
can turn harsh. We build sweeps of 1, 2 or 4 bars, with or without the lift.

**Loop roll.** Rolls halve, 1 beat to 1/2 to 1/4 to 1/8, in the last bar or two before a drop
([Crossfader](https://wearecrossfader.co.uk/blog/roll-effect-trick-how-its-done/),
[Thomann](https://www.thomannmusic.com/blog/inspire/dj-effects-chasing-the-dramatic-drop/),
[Engine DJ community](https://community.enginedj.com/t/using-roll-to-help-with-buildups-breakdowns/51756)) [P].
A slow song, or a voice in A's last bar, suits slower halves so words stay whole; a big drop into
a higher-energy B suits a two-bar roll. We build 1/2 to 1/8 (today), 1 to 1/4, or a two-bar roll.

**Drop swap.** The breath before the slam: half a beat at slow tempos, two beats into a strong
drop at fast ones, dry for a dense A, through a room for a voice. We build half or one (today)
beat, through a room (today) or dry. A two-beat breath was built too, and rated bad on reel
move-variations-2 (the slam waits too long); the half beat was rated good.

## 3. How the planner picks a variation

- Each move has a small grid of variations, today's shape always among them. A pure chooser reads
  the pair's facts at the two cues (tempos and their gap, genre families, A's energy and its trend
  into the exit, what B lands on and how hard, A singing into the exit, how soon B sings, B's
  pickup, both songs' sub-bass and brightness) and scores every variation. Each fact moves a
  variation's fit by a named amount; today's shape starts slightly ahead, so weak evidence keeps
  today's sound.
- The best variation is what the recipe builds. Its fit counts in the move's score, so a move
  whose best variation fits well climbs and one whose best variation fits badly drops. Its plain
  words ("a short, sharp spin for a fast song") join the transition's reasons.
- The same two songs at the same cues always give the same variation. Nothing is random.
- Each move's variations wait behind their own flag (`vary.<move>`) until a listening reel.

## 4. Left out, and why

- **Mashup:** off until the owner is happy with it.
- **Vocal ride:** the owner's favourite, but it is chosen outside the planner by the word-link
  search, and its length already tries 16, 12, 8 and 4 bars, longest first. Choosing the length
  from the songs' facts is filed in `docs/todo`.
- **Double drop, tempo bridge, loop room, tempo ramp, cut, word moves:** structural moves whose
  shape is set by their own fit checks, or rare by design.
- **Filter resonance:** needs a resonant filter in both engines.
- **The live engine in the browser** (`seamScript.ts`), which plays a transition only when its
  clip is not ready in time, never reads scripts and already plays standard shapes; filed in
  `docs/todo`.

## 5. Gaps

No source gives numbers for a bass swap's ramp time, a sweep's length or curve, a reverb's decay
in seconds, a brake's stop time or a backspin's length in beats. The grids above come from the
ranges the sources do give, and the owner's reel decides which variations stay.
