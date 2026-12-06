import type { Account } from './api';

/** Whether this account gets the local-first shell (ADR-0462/0463): the server decided the
 * local-first experience for it (BF-0455-03) and `cloud.local_first` is on in the one flag read.
 * Both must hold; with either off the legacy hosted pages render exactly as before. Kept apart
 * from CloudShell so deciding never loads the shell, the views or the browser engine. */
/** Whether this account can upload now: Cloud storage on (the hosted media grant, and the
 * workspace's music kept in the cloud). It is not whether the account keeps songs in its cloud
 * library: one switched to On this device keeps its uploaded songs, and they still play and count
 * toward Cloud storage. Ask that with `holdsHostedStorage` (api.ts) (T-20261129-5d34). */
export function isHostedAccount(account: Pick<Account, 'experience'> | null): boolean {
  return account?.experience?.hosted === true;
}
