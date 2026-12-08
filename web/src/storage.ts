/** This browser's localStorage, read and written one way. A private window, a full disk or a
 * blocked storage throws on every call, and nothing here is worth failing a page for, so a read
 * that cannot happen is null and a write that cannot happen says false. No React and no imports.
 * tests/test_ex_0114_side_effect_map.py reads these calls' keys for the side-effect register. */

export function readLocal(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}

export function writeLocal(key: string, value: string): boolean {
  try { localStorage.setItem(key, value); return true; } catch { return false; }
}

export function removeLocal(key: string): void {
  try { localStorage.removeItem(key); } catch { /* storage refused: there is nothing kept to remove */ }
}

/** The key this browser keeps its registered playback device id under, one per workspace. */
export const deviceKey = (workspaceId: string) => `selecta.device.${workspaceId}`;

/** This browser's playback device id in a workspace once it has registered, else null. */
export function thisDeviceId(workspaceId: string): string | null {
  return readLocal(deviceKey(workspaceId));
}
