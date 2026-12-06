import { type ButtonHTMLAttributes, useEffect, useRef, useState } from 'react';
import { Action, announce } from './controls';
import { Icon } from './Icon';

/** How long a copy button says it copied before it offers to copy again. */
export const COPIED_MS = 2000;

/** What the problem toast says when the browser will not let the page write to the clipboard. */
export const COPY_REFUSED = 'This browser didn’t let SelectaDJ copy that. Select it and copy it yourself.';

/**
 * The one copy action (T-20261125-ceb9). It says it copied only once the clipboard has really taken
 * the words: its copy mark turns into a drawn tick and its words become "Copied" for a moment, in
 * the room the words already had, so nothing beside it moves. A screen reader hears it once. A
 * browser that refuses, or has no clipboard here, gets the problem toast and the danger edge every
 * Action shows, never a "copied" that did not happen.
 */
export function CopyButton({ text, children = 'Copy', copiedWords = 'Copied', said, refused = COPY_REFUSED, onCopied, className, ...rest }: Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onClick' | 'children'> & {
  /** what goes on the clipboard, read at the press */
  text: string | (() => string);
  /** the button's words, "Copy" unless the page says what is copied */
  children?: string;
  copiedWords?: string;
  /** what a screen reader hears once it is copied, the copied words unless given */
  said?: string;
  /** the problem toast's words when the browser refuses */
  refused?: string;
  /** after a real copy, for a page that also says so somewhere else */
  onCopied?: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const timer = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const copy = async () => {
    const words = typeof text === 'function' ? text() : text;
    if (typeof navigator.clipboard?.writeText !== 'function') throw new Error(refused);
    await navigator.clipboard.writeText(words);
    setCopied(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCopied(false), COPIED_MS);
    announce(said ?? `${copiedWords}.`);
    onCopied?.();
  };
  // both words keep one slot; the one that is not true is drawn from data-label, as Action does
  const slot = (words: string, shown: boolean) => (
    <span aria-hidden={!shown || undefined} data-label={shown ? undefined : words} style={{ visibility: shown ? undefined : 'hidden' }}>{shown ? words : ''}</span>
  );
  return (
    <Action {...rest} className={className ? `copy-button ${className}` : 'copy-button'} data-copied={copied || undefined} run={copy} failed={refused} tick={false}>
      <span className="copy-mark" aria-hidden="true">
        <Icon name="copy" size="toolbar" />
        <svg className="copy-tick" viewBox="0 0 24 24" focusable="false"><path pathLength={1} d="m5 12 4 4L19 6" /></svg>
      </span>
      <span className="action-labels">{slot(children, !copied)}{slot(copiedWords, copied)}</span>
    </Action>
  );
}
