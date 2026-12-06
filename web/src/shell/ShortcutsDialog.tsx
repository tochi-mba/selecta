import { useFlags } from '../flags';
import { openGlossary } from '../state/glossaryRequests';
import { setPrefs, usePrefs } from '../state/prefs';
import type { Shortcut } from '../state/shortcuts';
import { Dialog } from '../ui/controls';

/** The Keyboard shortcuts dialog (`app.shortcuts`) and its two key choices. The Desktop app and the
 * server-free Cloud shell both open it, each with the shortcuts that work there. */
export function ShortcutsDialog({ shortcuts, onClose }: { shortcuts: readonly Shortcut[]; onClose: () => void }) {
  const on = useFlags();
  const preferences = usePrefs();
  return (
    <Dialog title="Keyboard shortcuts" onClose={onClose} footer={<>{on('app.glossary') && <button onClick={() => openGlossary()}>Music terms</button>}<button autoFocus data-autofocus onClick={onClose}>Close</button></>}>
      <dl className="keys">
        {shortcuts.map((shortcut) => (
          <div key={shortcut.id}>
            <dt><kbd>{shortcut.keys}</kbd></dt>
            <dd>{shortcut.label}</dd>
          </div>
        ))}
      </dl>
      <div className="row wrap">
        {on('app.command_palette') && (
          <label className="choice">
            <input type="checkbox" checked={preferences.palette} onChange={(event) => setPrefs({ palette: event.target.checked })} />
            Use Ctrl K for search and commands
          </label>
        )}
        <label className="choice">
          <input type="checkbox" checked={preferences.singleKeys} onChange={(event) => setPrefs({ singleKeys: event.target.checked })} />
          Use single-key shortcuts
        </label>
      </div>
    </Dialog>
  );
}
