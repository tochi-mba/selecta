/**
 * Canonical song matching & upload priority rules, mirroring `src/selecta/local_media/versions.py`.
 *
 * Handles case-insensitive titles/artists, Unicode accents, punctuation, `in'`/`ing`,
 * `(feat. ...)` / `(with ...)`, non-distinctive version suffixes (`(Official Video)`,
 * `(Single Version)`, `(Mixed)`, etc.), swapped collaborator order, and non-mixed > mixed priority.
 */

export const VERSION_TOLERANCE_S = 3.0;
export const MIXED_TOLERANCE_S = 120.0;
export const MIXED_MIN_DURATION_S = 30.0;

const GENERIC_TITLES = new Set(['intro', 'outro', 'interlude', 'skit', 'track', 'untitled']);

const PLACEHOLDER_ARTIST = /^\s*(?:<?unknown(?:\s+artist)?>?|various(?:\s+artists?)?|va|artist|none|n\/a|-)?\s*$/i;
const MIXED_MARKER = /[(\[]\s*mixed\s*[)\]]/i;
const TRAILING_DATE = /[\s_-]*\d{2}-\d{2}-\d{4}$/;
const LEADING_TRACK = /^(?:(?:\d\s+\d{2}\s+)|(?:0\d{2}\s+)|(?:\d{1,3}(?:\.\s*|_\s*|\)\s*|\s+[-\u2013\u2014]\s+)))+/;
const FEAT_CLAUSE = /(?:[([])?\b(?:feat\.?|ft\.?|featuring)\b[^)\]]*(?:[)\]])?/gi;
const WITH_PAREN = /[(\[]\s*\bwith\b[^)\]]*[)\]]/gi;
const FEAT_EXTRACT = /(?:feat\.?|ft\.?|featuring)\s+([^)\]]+)/gi;
const WITH_EXTRACT = /[(\[]\s*\bwith\b\s+([^)\]]+)[)\]]/gi;

const STRIP_TITLE_PARENS: readonly RegExp[] = [
  /[(\[]\s*mixed\s*[)\]]/gi,
  /[(\[]\s*official\s*(?:music\s*)?video\s*[)\]]/gi,
  /[(\[]\s*official\s*audio\s*[)\]]/gi,
  /[(\[]\s*official\s*visualizer\s*[)\]]/gi,
  /[(\[]\s*official\s*lyric\s*video\s*[)\]]/gi,
  /[(\[]\s*lyric\s*video\s*[)\]]/gi,
  /[(\[]\s*lyrics?\s*[)\]]/gi,
  /[(\[]\s*visualizer\s*[)\]]/gi,
  /[(\[]\s*audio\s*[)\]]/gi,
  /[(\[]\s*explicit\s*[)\]]/gi,
  /[(\[]\s*clean\s*[)\]]/gi,
  /[(\[]\s*hq\s*[)\]]/gi,
  /[(\[]\s*hd\s*[)\]]/gi,
  /[(\[]\s*4k\s*[)\]]/gi,
  /[(\[]\s*remastered(?:\s*\d{4})?\s*[)\]]/gi,
  /[(\[]\s*single\s*version\s*[)\]]/gi,
  /[(\[]\s*radio\s*(?:version|edit)\s*[)\]]/gi,
  /[(\[]\s*album\s*version\s*[)\]]/gi,
  /[(\[]\s*from\s+[^)\]]*soundtrack\s*[)\]]/gi,
];

const ARTIST_SPLIT = /\s*(?:,|&|\/|\bx\b|\bwith\b|\band\b|;|\+|\bfeat\.?\b|\bft\.?\b|\bfeaturing\b)\s*/i;
const ING_CONTRACTION = /\b([a-z]{3,})in['’]/g;
const NON_WORD = /[^\p{L}\p{N}\s]/gu;
const SEPARATORS = [' - ', ' \u2013 ', ' \u2014 '] as const;
const LOSSLESS_EXTS = new Set(['flac', 'wav', 'wave', 'aif', 'aiff', 'aifc', 'alac']);

function stripAccents(text: string): string {
  return text.normalize('NFKD').replace(/[\u0300-\u036f]/g, '');
}

export function isPlaceholderArtist(artist: string | null | undefined): boolean {
  return PLACEHOLDER_ARTIST.test(artist ?? '');
}

export function isMixedTitle(title: string, fileName?: string): boolean {
  if (MIXED_MARKER.test(title || '')) return true;
  if (fileName && MIXED_MARKER.test(fileName)) return true;
  return false;
}

export function resolveArtistTitle(title: string, artist: string): { title: string; artist: string } {
  let t = (title || '').trim();
  let a = (artist || '').trim();
  if (isPlaceholderArtist(a)) {
    let matched = false;
    for (const sep of SEPARATORS) {
      const idx = t.indexOf(sep);
      if (idx > 0) {
        const head = t.slice(0, idx).trim();
        const rest = t.slice(idx + sep.length).trim();
        if (head && rest && !isPlaceholderArtist(head)) {
          a = head;
          t = rest;
          matched = true;
          break;
        }
      }
    }
    if (!matched) a = '';
  }
  if (a) {
    const aFold = a.toLowerCase();
    for (const sep of SEPARATORS) {
      const idx = t.indexOf(sep);
      if (idx > 0) {
        const head = t.slice(0, idx).trim();
        const rest = t.slice(idx + sep.length).trim();
        if (head.toLowerCase() === aFold && rest) {
          t = rest;
          break;
        }
      }
    }
  }
  return { title: t, artist: a };
}

export function normalizeTitle(title: string): string {
  let s = stripAccents(title || '').toLowerCase().replace(/_/g, ' ').trim();
  s = s.replace(TRAILING_DATE, '').trim();
  const stripped = s.replace(LEADING_TRACK, '').trim();
  if (stripped) s = stripped;
  s = s.replace(FEAT_CLAUSE, ' ');
  s = s.replace(WITH_PAREN, ' ');
  for (const pat of STRIP_TITLE_PARENS) s = s.replace(pat, ' ');
  s = s.replace(ING_CONTRACTION, '$1ing');
  s = s.replace(NON_WORD, '');
  return s.replace(/\s+/g, ' ').trim();
}

export function artistTokens(artist: string, title = ''): string[] {
  const resolved = resolveArtistTitle(title, artist);
  if (!resolved.artist) return [];
  let combined = stripAccents(resolved.artist).toLowerCase().replace(/_/g, ' ');
  const titleLow = stripAccents(resolved.title).toLowerCase().replace(/_/g, ' ');
  const extras: string[] = [];
  for (const m of titleLow.matchAll(FEAT_EXTRACT)) if (m[1]) extras.push(m[1]);
  for (const m of titleLow.matchAll(WITH_EXTRACT)) if (m[1]) extras.push(m[1]);
  if (extras.length) combined = `${combined}, ${extras.join(', ')}`;

  const toks = new Set<string>();
  for (const part of combined.split(ARTIST_SPLIT)) {
    const norm = part.replace(NON_WORD, '').replace(/\s+/g, ' ').trim();
    if (norm.length >= 2) toks.add(norm);
    else if (!norm) {
      const sym = part.replace(/\s+/g, ' ').trim();
      if (sym && !isPlaceholderArtist(sym)) toks.add(sym);
    }
  }
  if (!toks.size) {
    const fallback = stripAccents(resolved.artist).toLowerCase().replace(/\s+/g, ' ').trim();
    if (fallback && !isPlaceholderArtist(fallback)) toks.add(fallback);
  }
  return [...toks].sort();
}

export function primaryArtist(artist: string, title = ''): string {
  const resolved = resolveArtistTitle(title, artist);
  if (!resolved.artist) return '';
  const low = stripAccents(resolved.artist).toLowerCase().replace(/_/g, ' ');
  for (const part of low.split(ARTIST_SPLIT)) {
    const norm = part.replace(NON_WORD, '').replace(/\s+/g, ' ').trim();
    if (norm.length >= 2) return norm;
  }
  const toks = artistTokens(artist, title);
  return toks[0] ?? '';
}

export function sameRecordingLength(
  one?: number | null,
  other?: number | null,
  oneMixed = false,
  otherMixed = false,
): boolean {
  if (one == null || other == null) return true;
  if (oneMixed === otherMixed) return Math.abs(one - other) <= VERSION_TOLERANCE_S;
  const mixedLen = oneMixed ? one : other;
  const cleanLen = oneMixed ? other : one;
  if (mixedLen < MIXED_MIN_DURATION_S) return false;
  if (mixedLen <= cleanLen) return cleanLen - mixedLen <= MIXED_TOLERANCE_S;
  return mixedLen - cleanLen <= VERSION_TOLERANCE_S;
}

export type SongCandidate = {
  title: string;
  artist: string;
  duration_s?: number | null;
  fileName?: string;
  size?: number;
};

export function sameSong(a: SongCandidate, b: SongCandidate): boolean {
  const ra = resolveArtistTitle(a.title, a.artist);
  const rb = resolveArtistTitle(b.title, b.artist);
  const nta = normalizeTitle(ra.title);
  const ntb = normalizeTitle(rb.title);
  if (!nta || nta !== ntb) return false;
  const toksA = artistTokens(ra.artist, ra.title);
  const toksB = new Set(artistTokens(rb.artist, rb.title));
  if (GENERIC_TITLES.has(nta)) {
    const pa = primaryArtist(ra.artist, ra.title);
    const pb = primaryArtist(rb.artist, rb.title);
    if (!pa || pa !== pb) return false;
  } else if (toksA.length || toksB.size) {
    if (!toksA.some((t) => toksB.has(t))) return false;
  }
  return sameRecordingLength(
    a.duration_s,
    b.duration_s,
    isMixedTitle(a.title, a.fileName),
    isMixedTitle(b.title, b.fileName),
  );
}

function isLosslessName(name?: string): boolean {
  if (!name) return false;
  const dot = name.lastIndexOf('.');
  return dot > 0 && LOSSLESS_EXTS.has(name.slice(dot + 1).toLowerCase());
}

/** Returns negative if `a` beats `b` as the preferred upload copy: non-mixed > mixed,
 * lossless > lossy, larger > smaller. */
export function betterUploadCandidate(a: SongCandidate, b: SongCandidate): number {
  const aMixed = isMixedTitle(a.title, a.fileName) ? 1 : 0;
  const bMixed = isMixedTitle(b.title, b.fileName) ? 1 : 0;
  if (aMixed !== bMixed) return aMixed - bMixed;
  const aLossless = isLosslessName(a.fileName) ? 0 : 1;
  const bLossless = isLosslessName(b.fileName) ? 0 : 1;
  if (aLossless !== bLossless) return aLossless - bLossless;
  return (b.size ?? 0) - (a.size ?? 0);
}
