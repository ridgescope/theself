'use client';

import { Suspense, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { ConsentRequest, SignedOut, oauthApi } from '@/lib/oauth-api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';

const ALL_SPACES = '';

const selectClass =
  'h-[36px] w-full rounded-[5px] border border-hairline-strong bg-white px-2 text-body text-ink focus:border-ink-subtle focus:outline-none';

/**
 * Where an application (ChatGPT) sends the person to ask for access to their tasks. The person chooses the space and
 * the rights and says yes or no; either answer leaves for the application's own address.
 */
export default function ConsentPage() {
  return (
    <Suspense fallback={<Frame>Loading...</Frame>}>
      <Consent />
    </Suspense>
  );
}

function Frame({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-dvh items-center justify-center bg-gray-50 p-4">
      <div className="w-full max-w-md rounded-lg bg-white p-8 shadow">
        <div className="mb-6 text-center text-xl font-bold text-gray-900">theself</div>
        {children}
      </div>
    </div>
  );
}

type State =
  | { step: 'loading' }
  | { step: 'signed-out' }
  | { step: 'gone'; message: string }
  | { step: 'ask'; request: ConsentRequest };

function Consent() {
  const id = useSearchParams().get('request') ?? '';
  const [state, setState] = useState<State>(
    id
      ? { step: 'loading' }
      : { step: 'gone', message: 'This page is opened by an application that asks for access. Start from the application.' }
  );
  const [spaceId, setSpaceId] = useState(ALL_SPACES);
  const [canWrite, setCanWrite] = useState(true);
  const [canDelete, setCanDelete] = useState(false);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    oauthApi
      .get(id)
      .then((request) => setState({ step: 'ask', request }))
      .catch((error: unknown) =>
        setState(
          error instanceof SignedOut
            ? { step: 'signed-out' }
            : { step: 'gone', message: error instanceof Error ? error.message : 'Something went wrong.' }
        )
      );
  }, [id]);

  if (state.step === 'loading') return <Frame>Loading...</Frame>;

  if (state.step === 'signed-out') {
    return (
      <Frame>
        <p className="text-center text-body text-ink">An application asks for access to your tasks. Sign in to answer.</p>
        <a
          href={oauthApi.signInUrl(id)}
          className="mt-6 flex w-full items-center justify-center rounded-lg border border-gray-300 bg-white px-4 py-3 font-medium text-gray-700 shadow-sm transition-colors hover:bg-gray-50"
        >
          Sign in with Google
        </a>
      </Frame>
    );
  }

  if (state.step === 'gone') {
    return (
      <Frame>
        <p role="alert" className="text-center text-body text-ink">
          {state.message}
        </p>
      </Frame>
    );
  }

  const { request } = state;

  // Either answer ends on the application's own address, which the server gives
  const answer = (send: () => Promise<{ redirect_to: string }>) => {
    setSending(true);
    setFailure(null);
    send()
      .then(({ redirect_to }) => {
        window.location.href = redirect_to;
      })
      .catch((error: unknown) => {
        setSending(false);
        if (error instanceof SignedOut) setState({ step: 'signed-out' });
        else setFailure(error instanceof Error ? error.message : 'Something went wrong.');
      });
  };

  return (
    <Frame>
      <h1 className="text-center text-body text-ink">
        <span className="font-semibold">{request.client_name}</span> asks for access to your tasks
      </h1>
      <p className="mt-1 text-center text-caption text-ink-subtle">
        The answer goes to {request.client_host} · you are signed in as {request.user_email}
      </p>

      <form
        className="mt-6"
        onSubmit={(e) => {
          e.preventDefault();
          answer(() => oauthApi.approve(request, { space_id: spaceId || null, can_write: canWrite, can_delete: canWrite && canDelete }));
        }}
      >
        <label className="block text-ui font-medium text-ink">
          Space
          <select value={spaceId} onChange={(e) => setSpaceId(e.target.value)} className={cn(selectClass, 'mt-1')}>
            <option value={ALL_SPACES}>All my spaces</option>
            {request.spaces.map((space) => (
              <option key={space.id} value={space.id}>
                {space.name}
              </option>
            ))}
          </select>
        </label>
        <label className="mt-3 block text-ui font-medium text-ink">
          It may
          <select
            value={canWrite ? 'write' : 'read'}
            onChange={(e) => setCanWrite(e.target.value === 'write')}
            className={cn(selectClass, 'mt-1')}
          >
            <option value="write">Read and write</option>
            <option value="read">Read only</option>
          </select>
        </label>
        <label className={cn('mt-3 flex w-fit items-center gap-2 text-ui text-ink', !canWrite && 'opacity-60')}>
          <input
            type="checkbox"
            checked={canWrite && canDelete}
            disabled={!canWrite}
            onChange={(e) => setCanDelete(e.target.checked)}
          />
          May delete tasks
        </label>
        <p className="mt-3 text-caption text-ink-subtle">
          It works with tasks, projects, sections and labels, and cannot manage your account or organizations.
          Connecting again replaces the earlier connection of this application. You can end it in Settings →
          Agents.
        </p>

        {failure && (
          <p role="alert" className="mt-3 text-ui text-red-600">
            {failure}
          </p>
        )}

        <div className="mt-6 flex gap-2">
          <button
            type="button"
            disabled={sending}
            onClick={() => answer(() => oauthApi.deny(request))}
            className="h-[40px] flex-1 rounded-[5px] border border-hairline-strong text-body font-medium text-ink transition-colors hover:bg-surface-hover cursor-pointer disabled:cursor-not-allowed disabled:opacity-60"
          >
            Deny
          </button>
          <Button type="submit" variant="brand" size="compact" disabled={sending} className="h-[40px] flex-1 shrink text-body">
            Allow
          </Button>
        </div>
      </form>
    </Frame>
  );
}
