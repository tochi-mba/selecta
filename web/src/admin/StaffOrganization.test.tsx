import { describe, expect, it } from 'vitest';
import { orgWords } from './StaffPage';
import { mfaWords } from './StaffOrganization';

describe('admin.workos_staff', () => {
  it('says each person’s MFA from their factors', () => {
    expect(mfaWords({ factors: 1, types: ['totp'] })).toEqual({ text: 'Authenticator app', tone: 'ok' });
    expect(mfaWords({ factors: 0, types: [] })).toEqual({ text: 'No second factor', tone: 'bad' });
    expect(mfaWords({ error: 'WorkOS did not answer as expected (WorkOSServerError).' }).tone).toBe('neutral');
    expect(mfaWords(null).text).toBe('Not read');
  });

  it('says what WorkOS did after a role change', () => {
    expect(orgWords({ connected: true, member: true }, 'a@x.test', true)).toEqual({ text: 'a@x.test is in the WorkOS staff organization.', tone: 'ok' });
    expect(orgWords({ connected: true, member: false }, 'a@x.test', false)?.text).toBe('a@x.test left the WorkOS staff organization.');
    expect(orgWords({ connected: true, member: false, error: 'WorkOS did not answer as expected (WorkOSServerError).' }, 'a@x.test', true)?.tone).toBe('bad');
    expect(orgWords({ connected: false }, 'a@x.test', true)).toBeNull();
    expect(orgWords(null, 'a@x.test', true)).toBeNull();
  });
});
