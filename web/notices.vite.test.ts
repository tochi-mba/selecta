// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { noticesText, shippedPackages } from './notices.vite.ts';

describe('third-party notices', () => {
  it('lists every production package, including the ones they pull in', async () => {
    const names = (await shippedPackages(import.meta.dirname)).map((pkg) => pkg.name);
    expect(names).toEqual(expect.arrayContaining(['react', 'react-dom', 'scheduler', 'onnxruntime-web', '@noble/hashes']));
    expect(names).not.toContain('vite');
  });

  it('carries the text for the vendored stretcher, the font and each package', async () => {
    const text = await noticesText(import.meta.dirname);
    expect(text).toContain('Signalsmith Audio Ltd');
    expect(text).toContain('The Space Grotesk Project Authors');
    expect(text).toContain('SIL OPEN FONT LICENSE Version 1.1');
    const silent = (await shippedPackages(import.meta.dirname)).filter((pkg) => !pkg.text && pkg.licence === 'not stated');
    expect(silent.map((pkg) => pkg.name)).toEqual([]);
  });
});
