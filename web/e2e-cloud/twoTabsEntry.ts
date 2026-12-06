// Test only: what the two-tabs upgrade spec (two-tabs-upgrade.cloud.ts) bundles and loads into
// two real pages of one browser, so the shipped library index and mix outbox run against the
// browser's own IndexedDB, with its own versionchange and blocked rules. Never part of the app.
export { MediaStore, mediaDbName } from '../src/media/store';
export { outboxWaiting, withOutbox } from '../src/cloud/outbox';
export { configureConnection, reportOffline } from '../src/cloud/connection';
export { OfflineError } from '../src/cloud/resilientRequest';
export { setFlags } from '../src/flags';
