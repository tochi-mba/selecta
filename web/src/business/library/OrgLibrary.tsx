import { LoadFailed } from '../components/LoadFailed';
import { useBusiness } from '../context';
import { LIBRARY_COPY } from '../copy/shell';
import { useLoad } from '../venue/useVenue';
import { ExplicitBulkEditor } from '../venue/ExplicitBulkEditor';
import { CopyFromPersonal } from './CopyFromPersonal';

export function OrgLibrary() {
  const { org, client, readOnly, offline, api, personalWorkspaceId } = useBusiness();
  const canCopy = (org.role === 'owner' || org.role === 'admin') && api && personalWorkspaceId && personalWorkspaceId !== org.workspace_id;
  const library = useLoad(() => client.librarySongs(org.id), [client, org.id]);
  const disabled = readOnly ? LIBRARY_COPY.readOnly : offline ? LIBRARY_COPY.offline : null;
  return <section className="biz biz-stack"><h1>{LIBRARY_COPY.title(org.name)}</h1>
    <p>{LIBRARY_COPY.intro}</p>
    {library.loading && !library.data && <p role="status">{LIBRARY_COPY.loading}</p>}
    {Boolean(library.error) && <LoadFailed retry={library.reload} retryLabel={LIBRARY_COPY.retry}>{LIBRARY_COPY.loadFailed}</LoadFailed>}
    {!library.loading && !library.data?.length && <p>{LIBRARY_COPY.empty}</p>}
    {canCopy && <CopyFromPersonal api={api} personalWorkspaceId={personalWorkspaceId} onCopied={() => { void library.reload(); }} />}
    {library.data && <section className="biz-card">
      <h2>{LIBRARY_COPY.explicitHeading}</h2>
      <ExplicitBulkEditor songs={library.data} disabled={disabled} onMark={async (song_ids, explicit) => {
        await client.markExplicit(org.id, { song_ids, explicit });
        await library.reload();
      }} />
    </section>}
  </section>;
}
