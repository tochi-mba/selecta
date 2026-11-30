import { describe, expect, it } from 'vitest';
import { readSheet, readSource } from '../test/sheets';

/**
 * Multi-device mobile ergonomics & GPU animation guard:
 * Locks in safe-area tokens, iOS zoom/tap/overscroll hygiene, dynamic viewport height usage,
 * and GPU-composited progress bars across the web app.
 */

const DYNAMIC_VIEWPORT_SHEETS = [
  'style.css',
  'styles/shell.css',
  'styles/boot.css',
  'display/display.css',
  'kiosk/kiosk.css',
  'guest/guest.css',
  'rooms/rooms.css',
  'cloud/cloud.css',
  'admin/admin.css',
  'business/shell/shell.css',
  'business/console/console.css',
] as const;

const GPU_PROGRESS_BARS: ReadonlyArray<{ file: string; selector: RegExp }> = [
  { file: 'style.css', selector: /\.handoff-progress\s+i\s*\{([^}]*)\}/ },
  { file: 'cloud/uploadPage/uploadPage.css', selector: /\.up-row-bar\s*\{([^}]*)\}/ },
  { file: 'listening-room/listeningRoom.css', selector: /\.lr-track-fill\s*\{([^}]*)\}/ },
  { file: 'styles/lucy.css', selector: /\.lucy-progress\s+i\s*\{([^}]*)\}/ },
  { file: 'styles/music-objects.css', selector: /\.length-scale\s+i\s*\{([^}]*)\}/ },
  { file: 'display/display.css', selector: /\.d-round-bar\s+i\s*\{([^}]*)\}/ },
  { file: 'guest/guest.css', selector: /\.g-round-bar\s+i\s*\{([^}]*)\}/ },
  { file: 'rooms/rooms.css', selector: /\.room-round-bar\s+i\s*\{([^}]*)\}/ },
];

describe('mobile ergonomics and GPU compositing guard', () => {
  it('defines all four safe-area inset tokens in tokens.css', () => {
    const tokens = readSource('styles/tokens.css');
    for (const edge of ['top', 'right', 'bottom', 'left']) {
      expect(tokens, `missing --safe-${edge}`).toMatch(new RegExp(`--safe-${edge}:\\s*env\\(safe-area-inset-${edge},\\s*0px\\)`));
    }
  });

  it('enforces touch ergonomics and iOS >=16px input floor in style.css', () => {
    const tokens = readSource('styles/tokens.css');
    expect(tokens).toMatch(/--text-md:\s*1rem;/);
    const css = readSheet('style.css');
    expect(css).toMatch(/overscroll-behavior-y:\s*none/);
    expect(css).toMatch(/touch-action:\s*manipulation/);
    expect(css).toMatch(/-webkit-tap-highlight-color:\s*transparent/);
    expect(css).toMatch(/:is\(input,\s*select,\s*textarea\)\s*\{[^}]*font-size:\s*var\(--text-md\)/);
  });

  it('uses dynamic/small viewport units instead of legacy 100vh in full-height sheets', () => {
    const offenders: string[] = [];
    for (const file of DYNAMIC_VIEWPORT_SHEETS) {
      const css = readSheet(file);
      if (/\b100vh\b/.test(css)) offenders.push(file);
    }
    expect(offenders, 'Use 100dvh or 100svh instead of legacy 100vh so iOS/Android address bars never clip content').toEqual([]);
  });

  it('animates all live progress bars via GPU-composited transform instead of layout width', () => {
    for (const { file, selector } of GPU_PROGRESS_BARS) {
      const css = readSheet(file);
      const match = selector.exec(css);
      expect(match, `${file} should define ${selector}`).not.toBeNull();
      const body = match![1];
      expect(body, `${file} ${selector} must set transform-origin`).toMatch(/transform-origin:/);
      expect(body, `${file} ${selector} must not transition width or inline-size`).not.toMatch(/transition:[^;]*(?:\bwidth\b|\binline-size\b)/);
    }
  });
});
