// Which chosen or dropped files are music, and reading a folder dropped on the page
// (`cloud.upload_page`). Nothing here uploads anything: it only decides what goes into the list.

/** The kinds the cloud library takes, by file name ending (storage/upload_preview.py TAKEN). */
export const AUDIO_ENDINGS: ReadonlySet<string> = new Set(['mp3', 'flac', 'wav', 'wave', 'aif', 'aiff', 'aifc', 'm4a', 'aac', 'ogg', 'oga', 'opus']);
/** What the file picker offers first. A folder choice ignores it, so every file is checked again. */
export const AUDIO_ACCEPT = 'audio/*,.aiff,.aif,.flac,.mp3,.m4a,.aac,.wav,.ogg,.opus';
/** The same kinds, as a person reads them. */
export const AUDIO_KINDS = 'MP3, FLAC, WAV, AIFF, M4A, AAC and Ogg audio';
/** A list takes this many songs at once: enough for a whole collection in a few goes, and a
 * number a phone can still scroll. */
export const LIST_LIMIT = 2000;
/** A dropped folder is read this far and no further, so a drive dropped by mistake ends. */
const WALK_LIMIT = 20_000;

const endingOf = (name: string) => {
  const dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
};

/** Whether a file is music the cloud library takes. A name starting with a dot is a file the
 * system leaves beside the real ones ("._song.mp3", ".DS_Store"), never a song. */
export function isAudioFile(file: { name: string; type?: string }): boolean {
  if (file.name.startsWith('.')) return false;
  const ending = endingOf(file.name);
  if (AUDIO_ENDINGS.has(ending)) return true;
  // an MP4 that the browser says is sound, or a file with no ending at all
  if (ending === 'mp4' || ending === '') return (file.type ?? '').startsWith('audio/');
  return false;
}

/** The music among some files, in the order given, and how many others were left out. */
export function pickAudio(files: readonly File[]): { audio: File[]; ignored: number } {
  const audio = files.filter(isAudioFile);
  return { audio, ignored: files.length - audio.length };
}

/** One file as the list tells two apart: the same name, size and date chosen twice is one song. */
export function fileKey(file: File, path?: string): string {
  const where = path || (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name;
  return `${where}\u0000${file.size}\u0000${file.lastModified}`;
}

/** The folder a song was chosen from, by its own name ("Album" for "Music/Album/01 Song.mp3"), or
 * nothing for a file chosen on its own. A list key (`fileKey`) works too: it starts with the path. */
export function folderOf(path: string | undefined): string | undefined {
  const where = (path ?? '').split('\u0000')[0].replace(/\\/g, '/');
  const parts = where.split('/').filter(Boolean);
  return parts.length > 1 ? parts[parts.length - 2] : undefined;
}

/** Whether this browser can choose a whole folder. A phone's picker has no folders to offer. */
export function canChooseFolder(): boolean {
  if (typeof document === 'undefined') return false;
  if (!('webkitdirectory' in document.createElement('input'))) return false;
  const coarseOnly = typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches && !window.matchMedia('(any-pointer: fine)').matches;
  return !coarseOnly;
}

type DropEntry = {
  isFile: boolean;
  isDirectory: boolean;
  file?: (found: (file: File) => void, failed: (error: unknown) => void) => void;
  createReader?: () => { readEntries: (found: (entries: DropEntry[]) => void, failed: (error: unknown) => void) => void };
};

const fileOf = (entry: DropEntry) => new Promise<File | null>((resolve) => {
  if (!entry.file) { resolve(null); return; }
  entry.file(resolve, () => resolve(null));
});

/** Everything in one folder: the browser hands a folder over a hundred entries at a time. */
async function childrenOf(entry: DropEntry): Promise<DropEntry[]> {
  const reader = entry.createReader?.();
  if (!reader) return [];
  const all: DropEntry[] = [];
  for (;;) {
    const batch = await new Promise<DropEntry[]>((resolve) => reader.readEntries(resolve, () => resolve([])));
    if (!batch.length) return all;
    all.push(...batch);
    if (all.length > WALK_LIMIT) return all;
  }
}

/** The files of a drop, reading any folder in it all the way down. The entries are taken at once,
 * inside the drop event, because the browser empties the drop as soon as that event ends. */
export function filesFromDrop(transfer: DataTransfer | null): Promise<File[]> {
  if (!transfer) return Promise.resolve([]);
  const plain = Array.from(transfer.files ?? []);
  const entries: DropEntry[] = [];
  for (const item of Array.from(transfer.items ?? [])) {
    const take = (item as DataTransferItem & { webkitGetAsEntry?: () => unknown }).webkitGetAsEntry;
    const entry = item.kind === 'file' && typeof take === 'function' ? (take.call(item) as DropEntry | null) : null;
    if (entry) entries.push(entry);
  }
  if (!entries.some((entry) => entry.isDirectory)) return Promise.resolve(plain);
  return (async () => {
    const found: File[] = [];
    const waiting = [...entries];
    let seen = 0;
    while (waiting.length && seen < WALK_LIMIT) {
      const entry = waiting.shift()!;
      seen += 1;
      if (entry.isDirectory) waiting.push(...await childrenOf(entry));
      else if (entry.isFile) {
        const file = await fileOf(entry);
        if (file) found.push(file);
      }
    }
    return found;
  })();
}

/** Whether a drag carries files at all (text dragged across the page is not an upload). */
export function carriesFiles(transfer: DataTransfer | null | undefined): boolean {
  return Array.from(transfer?.types ?? []).includes('Files');
}
