import { useEffect, useState } from 'react';
import { useFlag } from '../../flags';
import { watchArrivingCovers } from '../../media/art';
import { getArtUrl } from '../../media/artStore';

/** cloud.connect_covers (T-20261125-c52a): the covers inside the songs' own files, appearing as the
 * check reads them. Real covers only (ADR-0478): until one has been read this draws nothing at all,
 * and nothing is generated in a cover's place. Decorative: the count beside it says the progress. */
export function ArrivingCovers() {
  const covering = useFlag('cloud.connect_covers');
  const embedded = useFlag('library.art_embedded');
  const on = covering && embedded;
  const [covers, setCovers] = useState<{ sha: string; src: string }[]>([]);
  useEffect(() => {
    if (!on) return undefined;
    let live = true;
    const stop = watchArrivingCovers((shas) => {
      void Promise.all(shas.map(async (sha) => ({ sha, src: await getArtUrl(sha, 'small') }))).then((found) => {
        if (live) setCovers(found.filter((one): one is { sha: string; src: string } => !!one.src));
      });
    });
    return () => { live = false; stop(); };
  }, [on]);
  if (!on || !covers.length) return null;
  return (
    <ul className="cloud-arriving-covers" aria-hidden="true">
      {covers.map((cover) => <li key={cover.sha} data-arrive=""><img src={cover.src} alt="" width={48} height={48} /></li>)}
    </ul>
  );
}
