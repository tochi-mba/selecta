import { AuthKitProvider } from '@workos-inc/authkit-react';
import { useEffect } from 'react';
import { CloudApp } from './CloudApp';
import { authKitConfig, followReturnTo } from './authConfig';
import { noteSessionEnded } from './authTrail';
import { BrandMark } from '../ui/BrandMark';
import { persistAfterFirstImport } from './persistence';
import { watchImportInBackground } from './backgroundImport';
import { watchInstallMoments } from './installMoments';
import { askLandingFlags } from './welcome/landingFlags';

export function CloudRoot({ clientId }: { clientId: string }) {
  // The first finished import asks the browser to keep SelectaDJ's details (plan W5b).
  useEffect(() => persistAfterFirstImport(), []);
  // An import keeps going in a hidden tab and says how far it got; installing is offered at the
  // moments it helps (flag `app.install`, checked when an offer is due).
  useEffect(() => watchImportInBackground(), []);
  useEffect(() => watchInstallMoments(), []);
  // The landing page's features are decided before anyone signs in (welcome/landingFlags.ts):
  // asked here, alongside the sign-in check, so the answer is in before the page is drawn.
  useEffect(() => { void askLandingFlags(); }, []);
  const config = authKitConfig(import.meta.env);
  if ('error' in config) {
    return <main className="cloud-runtime-message"><BrandMark className="cloud-mark" /><h1>Cloud sign-in needs configuration</h1><p>{config.error}</p></main>;
  }
  return (
    <AuthKitProvider
      clientId={clientId}
      apiHostname={config.apiHostname}
      devMode={config.devMode}
      onRedirectCallback={({ state }) => followReturnTo(state)}
      // the only real sign-out: AuthKit could not renew the session and removed it (authTrail.ts)
      onRefreshFailure={() => noteSessionEnded()}
    >
      <CloudApp />
    </AuthKitProvider>
  );
}
