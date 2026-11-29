import { Badge, Notice, SettingsCard } from './AccountLayout';
import { DRAFT_BANNER, PRIVACY_NOTICE_DRAFT } from './privacyNoticeDraftText';

/** The draft privacy notice under Settings, behind the off-by-default `cloud.privacy_notice_draft`
 * flag (SC-0412-01). An explicit `true` is needed, so a server that doesn't know the flag never
 * shows it. */
export const PRIVACY_DRAFT_FLAG = 'cloud.privacy_notice_draft';

export function showsPrivacyDraft(features: Record<string, boolean> | undefined) {
  return features?.[PRIVACY_DRAFT_FLAG] === true;
}

/** A point only the owner or the adviser can settle sits in square brackets in the text. */
const OPEN_POINT = /(\[[^\]]+\])/;

/** Every point still to confirm, in the words the page shows for it. */
export function openPoints(): string[] {
  return PRIVACY_NOTICE_DRAFT.flatMap((section) => section.paragraphs).flatMap((paragraph) => paragraph.split(OPEN_POINT)).filter((part) => OPEN_POINT.test(part)).map(toConfirm);
}

/** "[registered address, to be confirmed]" reads "To confirm: registered address". */
function toConfirm(point: string): string {
  const what = point.slice(1, -1).replace(/,? ?to be confirmed:? ?/g, ' ').replace(/\s+;/g, ';').replace(/\s+/g, ' ').trim();
  if (!what) return 'To confirm';
  return what.startsWith('once ') ? `To confirm ${what}` : `To confirm: ${what}`;
}

/** One paragraph of the draft, with each open point marked as a note to the reviewer and never
 * left as raw brackets in the sentence. */
function DraftParagraph({ text }: { text: string }) {
  return <p>{text.split(OPEN_POINT).map((part, index) => (OPEN_POINT.test(part) ? <mark key={index}>{toConfirm(part)}</mark> : part))}</p>;
}

export function PrivacyNoticeDraft() {
  return (
    <SettingsCard id="cloud-privacy-draft" className="cloud-prose" title="Privacy notice" badge={<Badge tone="warn">Draft</Badge>}>
      <Notice tone="warn" role="note"><strong>{DRAFT_BANNER}</strong></Notice>
      {PRIVACY_NOTICE_DRAFT.map((section) => (
        <div key={section.heading}>
          <h4>{section.heading}</h4>
          {section.paragraphs.map((paragraph) => <DraftParagraph key={paragraph} text={paragraph} />)}
        </div>
      ))}
    </SettingsCard>
  );
}
