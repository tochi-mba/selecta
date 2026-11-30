// The names CloudApp says on `window` when the workspace event stream reports something, kept
// apart from the modules that listen for them. CloudApp is in the download a signed-out visitor
// gets; a name imported from the listening module brought that whole module (Lucy's settings, the
// browser catalogue, the request list) with it. Each listening module still exports its own name.

/** A Lucy turn was settled (views/LucyCloudSettings.tsx). */
export const LUCY_TURNS_EVENT = 'selecta:lucy-turns';
/** Lucy's usage moved, topic `lucy.usage` (lucyUsage.ts). */
export const LUCY_USAGE_EVENT = 'selecta:lucy-usage';
/** One `requests.room` event on the workspace stream (deviceMusicRequests.ts). */
export const ROOM_REQUEST_EVENT = 'selecta:room-request';
/** The server says the library changed (deviceMusicRequest.ts). */
export const CATALOGUE_CHANGED_EVENT = 'selecta:catalogue-changed';
