/**
 * Loads the feel system's page sheets (styles/pageFeel.ts) with a root that draws pages: the local
 * app, the Cloud's signed-in root and the Cloud shell opened with no connection (T-20261130-0241).
 * main.tsx used to load them, so the sign-in page waited for them; now they come with the pages,
 * still before every sheet a page brings.
 *
 * A built page adds a lazy chunk's stylesheets as links, in order, the moment its import starts.
 * The sheets' import is started first, so their link goes in before any of the root's, and both
 * downloads run together. While developing, a sheet is added when its module runs, so the root
 * waits for the sheets first.
 */
export function withPageFeel<T>(load: () => Promise<T>): Promise<T> {
  const sheets = import('../styles/pageFeel');
  if (import.meta.env.DEV) return sheets.then(load);
  return Promise.all([sheets, load()]).then(([, root]) => root);
}
