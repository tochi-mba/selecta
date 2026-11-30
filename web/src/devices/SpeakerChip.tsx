import { Icon } from '../ui/Icon';
import type { ChipWords } from './speakerSwitch';
import './speakerSwitch.css';

// devices.speaker_picker: the one control that says where the music plays and opens Play on. It is
// the same button on Listen (a line under the transport, `page`) and in the mini player on every
// other page (`mini`, the speaker's name beside a speaker mark), so on a phone it is always one tap
// away. Its words come from speakerSwitch.ts; it never says anything the session has not.

/** What a screen reader hears after the sentence: what the button does. */
export const CHOOSE = 'Choose where the music plays';

export function SpeakerChip({ words, variant, open, underWay, onOpen }: {
  words: ChipWords;
  variant: 'mini' | 'page';
  /** the Play on list is open */
  open: boolean;
  /** music is under way: the page line offers Change, else Choose */
  underWay: boolean;
  onOpen: () => void;
}) {
  const name = `${words.sentence}. ${CHOOSE}`;
  if (variant === 'mini') {
    return (
      <button type="button" className="speaker-chip" data-variant="mini" data-tone={words.tone} aria-haspopup="dialog" aria-expanded={open} aria-label={name} title={name} onClick={onOpen} data-testid="speaker-chip">
        <Icon name="speaker" size="toolbar" />
        <span className="speaker-chip-label" dir="auto">{words.label}</span>
      </button>
    );
  }
  return (
    <button type="button" className="speaker-chip" data-variant="page" data-tone={words.tone} aria-haspopup="dialog" aria-expanded={open} aria-label={name} onClick={onOpen} data-testid="speaker-line">
      <Icon name="speaker" />
      <span className="speaker-chip-words" dir="auto">{words.lead}<b>{words.name}</b>{words.tail}</span>
      <span className="speaker-chip-change">{underWay ? 'Change' : 'Choose'}</span>
    </button>
  );
}
