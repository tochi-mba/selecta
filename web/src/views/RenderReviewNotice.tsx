import { RenderReview } from '../api';

export const LISTEN_THROUGH_NOTICE =
  'Some transitions in this mix may sound different after rendering. Listen through before playing it live.';

export function RenderReviewNotice({
  review,
  onPreviewAffected,
  onDismiss,
}: {
  review?: RenderReview | null;
  onPreviewAffected?: (pairKey: string) => void;
  onDismiss?: () => void;
}) {
  if (!review || !review.needs_listen_through) return null;
  const affected = review.affected_transitions ?? [];
  const first = affected[0];
  return (
    <div className="banner warning render-review-notice" role="status" aria-live="polite">
      <div className="render-review-copy">
        <p>{review.notice || LISTEN_THROUGH_NOTICE}</p>
        {affected.length > 0 && (
          <p className="hint">
            {affected.length === 1
              ? '1 transition changed since the last saved render.'
              : `${affected.length} transitions changed since the last saved render.`}
          </p>
        )}
      </div>
      <div className="row wrap">
        {first && onPreviewAffected && (
          <button type="button" className="primary" onClick={() => onPreviewAffected(first)}>
            Preview affected transition
          </button>
        )}
        {onDismiss && (
          <button type="button" onClick={onDismiss}>
            Mark as listened
          </button>
        )}
      </div>
    </div>
  );
}
