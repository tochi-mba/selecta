import { sizeWords } from '../../ui/amounts';
import { CSSProperties, memo, useEffect, useMemo, useState } from 'react';
import { Status, type StatusKind } from '../../ui/controls';
import { Truncate } from '../../ui/format';
import { IconButton } from '../../ui/primitives';
import { memberWords, percentOf, stateOf } from './uploadPageWords';
import { removeItem, retryItem, stopItem } from './uploadRun';
import { type UploadItem } from './uploadRunState';

// The chosen songs, one line each: name, size and where it is (`cloud.upload_page`). A long list
// stays usable: it scrolls inside its own frame, a row that did not change is not drawn again, and
// only so many rows are drawn at once.

/** Rows drawn before "Show more", and how many more each press adds. */
const LIST_STEP = 200;

const NEEDS_SOMETHING = new Set(['failed', 'stopped']);

/** One song. `label` and `status` let Upload music's pipeline (`cloud.upload_pipeline`) name it
 * by its tags and say where its analysis is; each row is otherwise the same everywhere. */
export const Row = memo(function Row({ item, scope, idle, label, status, posinset, setsize }: {
  item: UploadItem;
  scope: string;
  idle: boolean;
  label?: string;
  status?: { kind: StatusKind; words: string };
  /** Its place in a list drawn a screenful at a time, for a screen reader. */
  posinset?: number;
  setsize?: number;
}) {
  const state = status ?? stateOf(item);
  const name = label ?? item.name;
  const moving = item.state === 'uploading' || item.state === 'finishing' || item.state === 'verifying';
  const share = item.state === 'finishing' || item.state === 'verifying' ? 100 : percentOf(item);
  return (
    <li className="up-row" data-state={item.state} aria-posinset={posinset} aria-setsize={setsize}>
      <div className="up-row-words">
        <Truncate text={name} className="up-row-name" />
        <p className="up-row-meta">
          <span className="up-row-size">{sizeWords(item.size)}</span>
          {/* before the start nothing is waiting on anything: the size is all there is to say */}
          {!(idle && item.state === 'waiting') && <Status kind={state.kind}>{state.words}</Status>}
        </p>
        {item.detail && <p className="up-row-detail">{memberWords(item.detail)}</p>}
      </div>
      <div className="up-row-acts">
        {(item.state === 'checking' || item.state === 'uploading') && <button type="button" className="small quiet" aria-label={`Stop ${name}`} onClick={() => stopItem(scope, item.id)}>Stop</button>}
        {item.state === 'failed' && <button type="button" className="small" aria-label={`Try ${name} again`} onClick={() => retryItem(scope, item.id)}>Try again</button>}
        {item.state === 'stopped' && <button type="button" className="small" aria-label={`Carry on ${name}`} onClick={() => retryItem(scope, item.id)}>Carry on</button>}
        {(item.state === 'waiting' || NEEDS_SOMETHING.has(item.state)) && <IconButton type="button" icon="close" label={`Remove ${name}`} onClick={() => removeItem(scope, item.id)} />}
      </div>
      {/* decoration: the percent is in the words above */}
      {moving && <i className="up-row-bar" aria-hidden="true" style={{ '--share': String(Math.max(0, Math.min(1, share / 100))) } as CSSProperties} />}
    </li>
  );
});

export function UploadList({ items, scope, idle }: {
  items: readonly UploadItem[];
  scope: string;
  /** Nothing has started yet. */
  idle: boolean;
}) {
  const [shown, setShown] = useState(LIST_STEP);
  const [only, setOnly] = useState(false);
  const attention = useMemo(() => items.filter((item) => NEEDS_SOMETHING.has(item.state)), [items]);
  // nothing left to look at: back to the whole list
  useEffect(() => { if (only && attention.length === 0) setOnly(false); }, [only, attention.length]);
  const list = only ? attention : items;
  const drawn = list.length > shown ? list.slice(0, shown) : list;
  const more = list.length - drawn.length;
  return (
    <div className="up-list-frame">
      {attention.length > 0 && items.length > attention.length && (
        <div className="up-list-tools">
          <button type="button" className="small quiet" aria-pressed={only} onClick={() => setOnly((was) => !was)}>
            {only ? 'Show every song' : `Show only the ${attention.length} that ${attention.length === 1 ? 'needs' : 'need'} attention`}
          </button>
        </div>
      )}
      {/* focusable, so a long list scrolls from the keyboard */}
      <ul className="up-list" aria-label="Songs in this upload" tabIndex={list.length > 8 ? 0 : undefined}>
        {drawn.map((item) => <Row key={item.id} item={item} scope={scope} idle={idle} />)}
      </ul>
      {more > 0 && (
        <div className="up-list-more">
          <button type="button" className="small" onClick={() => setShown((was) => was + LIST_STEP)}>{`Show ${Math.min(LIST_STEP, more).toLocaleString()} more`}</button>
          <span>{`${more.toLocaleString()} more in this list`}</span>
        </div>
      )}
    </div>
  );
}
