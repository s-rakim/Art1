import { useQuery } from '@tanstack/react-query';
import { Linking, View } from 'react-native';

import { api, ApiError, unwrap } from '@/api/client';
import { useAuth } from '@/lib/auth';
import { config } from '@/lib/config';
import { label } from '@/lib/format';
import { Guard } from '@/lib/guard';
import { color } from '@/theme';
import { Badge, Button, Card, H2, Header, Notice, Screen, Skeleton, T, confirm } from '@/ui';

const when = (iso: string) =>
  new Date(iso).toLocaleString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

/**
 * Where a rider applicant waits. Applications are made on the website, not
 * in the app; this screen only shows how the application stands and, once the
 * team has booked it, when and where the interview is.
 */
export default function Apply() {
  return (
    <Guard area="applicant">
      <ApplyInner />
    </Guard>
  );
}

function ApplyInner() {
  const { me, refetchMe, signOut } = useAuth();
  const app = useQuery({
    queryKey: ['rider', 'application'],
    queryFn: async () => {
      try {
        return await unwrap(api.GET('/api/v1/rider/me'));
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });
  const status = app.data?.status;
  const interview = app.data?.interview_at ? `${when(app.data.interview_at)}${app.data.interview_place ? `, ${app.data.interview_place}` : ''}` : null;
  const openWebsite = () => Linking.openURL(`${config.apiUrl}/rider/apply`);

  return (
    <View style={{ flex: 1, backgroundColor: color.mainBackground }}>
      <Header title="Ride with The Bazaar" subtitle={me?.email ?? undefined} />
      <Screen
        refreshing={app.isRefetching}
        onRefresh={() => {
          app.refetch();
          refetchMe();
        }}
      >
        {app.isLoading ? <Skeleton rows={3} /> : null}
        {status && status !== 'rejected' ? (
          <Card>
            <Badge tone={status === 'active' ? 'success' : 'warning'} text={label(status)} />
            <H2>{status === 'applicant' ? 'Thanks, we have your application' : 'Your account'}</H2>
            <T muted>
              {status === 'applicant'
                ? interview
                  ? `Your interview with the market team is booked for ${interview}. That's where you agree your commission. Pull down to check again.`
                  : 'The market team will get in touch to book an interview, where you agree your commission. Pull down to check again.'
                : status === 'suspended'
                  ? `Your rider account is paused.${app.data?.review_note ? ` Note: ${app.data.review_note}` : ''}`
                  : 'You are hired. Pull down to open the rider app.'}
            </T>
          </Card>
        ) : null}
        {!app.isLoading && (!status || status === 'rejected') ? (
          <Card>
            {status === 'rejected' ? (
              <Notice tone="warning" text={`Your last application wasn't accepted.${app.data?.review_note ? ` ${app.data.review_note}` : ''} You can apply again on the website.`} />
            ) : (
              <T muted>Rider applications are made on our website. Fill in the form there, and once the team has interviewed and hired you, sign in here to start riding.</T>
            )}
            <Button title="Apply on the website" icon="open-in-new" onPress={openWebsite} />
          </Card>
        ) : null}
        <Button title="Sign out" variant="ghost" onPress={async () => (await confirm('Sign out?', 'You can sign back in any time.', 'Sign out')) && signOut()} />
      </Screen>
    </View>
  );
}
