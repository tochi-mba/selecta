import type { ReactNode } from 'react';

/** A read that failed, said where its content would be, with a button that reads it again. */
export function LoadFailed({ children, retry, retryLabel = 'Retry' }: { children: ReactNode; retry: () => unknown; retryLabel?: string }) {
  return <p role="alert">{children} <button type="button" onClick={() => { void retry(); }}>{retryLabel}</button></p>;
}
