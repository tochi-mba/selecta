import type { Browser, Page } from '@playwright/test';

/**
 * Where the time after each step went, from a Chrome trace: the page's main thread's own work
 * (script, style, layout, paint) and the rest (raster, compositing, GPU), summed per step. A spec
 * that misses a responsiveness budget runs its steps again under this, so a CI log says whether a
 * slow key press was handlers, style recalculation or paint, without a profile on anyone's machine.
 */

type TraceEvent = { name: string; ph: string; ts: number; dur?: number; pid: number; tid: number; args?: { data?: { message?: string } } };
export type Step = { name: string; run: () => Promise<unknown> };

const CATEGORIES = ['devtools.timeline', 'disabled-by-default-devtools.timeline', 'blink', 'cc', 'gpu', 'viz'];
/** The biggest costs per step, each at least this many milliseconds. */
const SHOWN = 12;
const FLOOR_MS = 3;

/** Two frames painted after now: what a step waits for, so its drawing lands in its own step. */
export const painted = (page: Page) => page.evaluate(() => new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))));

export async function traceBreakdown(browser: Browser, page: Page, steps: Step[]): Promise<Record<string, Record<string, number>>> {
  const stamp = (name: string) => page.evaluate((label) => console.timeStamp(label), name);
  await browser.startTracing(page, { categories: CATEGORIES });
  for (const [index, step] of steps.entries()) {
    await stamp(`step-${index}`);
    await step.run();
  }
  await stamp(`step-${steps.length}`);
  const raw = JSON.parse((await browser.stopTracing()).toString('utf8')) as { traceEvents?: TraceEvent[] } | TraceEvent[];
  const events = Array.isArray(raw) ? raw : raw.traceEvents ?? [];
  const stamps = events.filter((event) => event.name === 'TimeStamp' && event.args?.data?.message?.startsWith('step-')).sort((a, b) => a.ts - b.ts);
  // the stamps come from the page's main thread, so that is the thread they name
  const main = new Set(stamps.map((event) => `${event.pid}:${event.tid}`));
  const out: Record<string, Record<string, number>> = {};
  for (let at = 0; at < stamps.length - 1; at += 1) {
    const sums: Record<string, number> = {};
    for (const event of events) {
      if (event.ph !== 'X' || !event.dur || event.ts < stamps[at].ts || event.ts >= stamps[at + 1].ts) continue;
      const key = `${main.has(`${event.pid}:${event.tid}`) ? 'main' : 'other'} ${event.name}`;
      sums[key] = (sums[key] ?? 0) + event.dur / 1000;
    }
    const top = Object.entries(sums).filter(([, ms]) => ms >= FLOOR_MS).sort((a, b) => b[1] - a[1]).slice(0, SHOWN);
    out[steps[at]?.name ?? `step ${at}`] = Object.fromEntries(top.map(([key, ms]) => [key, Math.round(ms)]));
  }
  return out;
}
