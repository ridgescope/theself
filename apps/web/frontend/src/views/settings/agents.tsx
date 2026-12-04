'use client';

import { useId, useState } from 'react';
import { format } from 'date-fns';
import { Check, Copy, X } from 'lucide-react';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { useSpace } from '@/contexts/space-context';
import { useAgents, useCreateAgent, useRevokeAgents } from '@/hooks/use-agents';
import { parseServerDate } from '@/lib/dates';
import { cn } from '@/lib/utils';
import { AgentGrant, AgentGrantCreated } from '@/types';
import { Section, selectClass } from './section';
import { Button } from '@/components/ui/button';

const ALL_SPACES_VALUE = '';

const day = (value: string) => format(parseServerDate(value), 'd MMM yyyy');

const rightsLabel = (grant: Pick<AgentGrant, 'can_write' | 'can_delete'>) =>
  !grant.can_write ? 'Read only' : grant.can_delete ? 'Read, write and delete' : 'Read and write';

/** The token of a grant that was just issued. It cannot be shown again: only its hash is stored. */
function NewToken({ grant, onDone }: { grant: AgentGrantCreated; onDone: () => void }) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(grant.token);
      setCopied(true);
    } catch {
      // No clipboard access: the token is in the field, selectable
    }
  };

  return (
    <div role="status" className="mt-4 rounded-[5px] border border-hairline-strong bg-surface-hover p-3">
      <div className="text-body font-semibold text-ink">Token of “{grant.name}”</div>
      <p className="mt-1 text-ui text-ink-muted">
        Copy it now. It is shown this once and cannot be shown again; if it is lost, revoke the access and create
        another.
      </p>
      <div className="mt-2 flex items-center gap-2">
        <input
          readOnly
          aria-label="Token"
          value={grant.token}
          onFocus={(e) => e.target.select()}
          className="h-[32px] min-w-0 flex-1 rounded-[5px] border border-hairline-strong bg-white px-2 font-mono text-caption text-ink focus:border-ink-subtle focus:outline-none"
        />
        <Button type="button" variant="brand" size="compact" onClick={copy} className="gap-1.5">
          {copied ? <Check aria-hidden="true" className="h-4 w-4" /> : <Copy aria-hidden="true" className="h-4 w-4" />}
          {copied ? 'Copied' : 'Copy'}
        </Button>
        <button
          type="button"
          onClick={onDone}
          className="h-[32px] shrink-0 rounded-[5px] px-3 text-ui font-medium text-ink-soft transition-colors hover:bg-surface-active cursor-pointer"
        >
          Done
        </button>
      </div>
    </div>
  );
}

function AgentRow({ grant }: { grant: AgentGrant }) {
  const revoke = useRevokeAgents();
  const [confirming, setConfirming] = useState(false);

  return (
    <li className="flex items-center gap-3 py-2">
      <div className="min-w-0 flex-1">
        <div className="truncate text-body text-ink">{grant.name}</div>
        <div className="truncate text-caption text-ink-subtle">
          {grant.space_name ?? 'All my spaces'} · {rightsLabel(grant)} · created {day(grant.created_at)} ·{' '}
          {grant.last_used_at ? `last used ${day(grant.last_used_at)}` : 'never used'}
          {grant.expires_at && ` · expires ${day(grant.expires_at)}`}
        </div>
      </div>
      {grant.token_hint && (
        <span className="shrink-0 font-mono text-caption text-ink-subtle" title="The beginning of the token">
          {grant.token_hint}…
        </span>
      )}
      {grant.kind === 'oauth' && (
        <span
          className="shrink-0 text-caption text-ink-subtle"
          title="An application you connected by signing in, not by a token. It is revoked by itself after 90 days without use."
        >
          Connected app
        </span>
      )}
      <button
        type="button"
        aria-label={`Revoke ${grant.name}`}
        title="Revoke"
        disabled={revoke.isPending}
        onClick={() => setConfirming(true)}
        className="shrink-0 rounded p-1 text-ink-subtle hover:bg-surface-hover hover:text-ink cursor-pointer"
      >
        <X aria-hidden="true" className="h-4 w-4" />
      </button>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Revoke “${grant.name}”?`}
        description={
          grant.kind === 'oauth'
            ? 'The application loses its access at once. To use it again you will have to connect it again.'
            : 'Its token stops working at once. This cannot be undone: the agent will need a new access.'
        }
        confirmLabel="Revoke"
        cancelLabel="Cancel"
        onConfirm={() => revoke.mutate([grant.id])}
        variant="destructive"
      />
    </li>
  );
}

/** Tokens for LLM agents: each opens one space (or all of them) with rights of its own and is revoked separately. */
export function Agents() {
  const { spaces, current } = useSpace();
  const { data: grants = [], isLoading, error } = useAgents();
  const createAgent = useCreateAgent();
  const revoke = useRevokeAgents();
  const [name, setName] = useState('');
  const [spaceId, setSpaceId] = useState<string | null>(null);
  const [canWrite, setCanWrite] = useState(true);
  const [canDelete, setCanDelete] = useState(false);
  const [created, setCreated] = useState<AgentGrantCreated | null>(null);
  const [confirmingAll, setConfirmingAll] = useState(false);
  const nameId = useId();
  // Until a space is chosen: the one the person is working in
  const chosenSpace = spaceId ?? current.id;
  const canCreate = name.trim().length > 0 && !createAgent.isPending;

  return (
    <Section
      title="Agents"
      description="Access for LLM agents such as Claude Code. An agent works with tasks, projects, sections and labels under its own token; it cannot manage your account or organizations. An access for one space cannot reach any other."
    >
      {isLoading ? (
        <p className="text-ui text-ink-subtle">Loading...</p>
      ) : error ? (
        <p className="text-ui text-ink-subtle">Couldn&apos;t load the accesses ({error.message})</p>
      ) : grants.length > 0 ? (
        <>
          <ul className="divide-y divide-hairline border-y border-hairline">
            {grants.map((grant) => (
              <AgentRow key={grant.id} grant={grant} />
            ))}
          </ul>
          {grants.length > 1 && (
            <Button
              type="button"
              variant="subtle"
              size="compact"
              disabled={revoke.isPending}
              onClick={() => setConfirmingAll(true)}
              className="mt-3"
            >
              Revoke all
            </Button>
          )}
          <ConfirmDialog
            open={confirmingAll}
            onOpenChange={setConfirmingAll}
            title="Revoke every agent access?"
            description={`All ${grants.length} tokens stop working at once. This cannot be undone.`}
            confirmLabel="Revoke all"
            cancelLabel="Cancel"
            onConfirm={() => revoke.mutate(grants.map((grant) => grant.id))}
            variant="destructive"
          />
        </>
      ) : (
        <p className="text-ui text-ink-subtle">No agent has access.</p>
      )}

      {created && <NewToken grant={created} onDone={() => setCreated(null)} />}

      <form
        className="mt-5"
        onSubmit={(e) => {
          e.preventDefault();
          if (!canCreate) return;
          createAgent.mutate(
            {
              name: name.trim(),
              space_id: chosenSpace || null,
              can_write: canWrite,
              can_delete: canWrite && canDelete,
            },
            {
              onSuccess: (grant) => {
                setCreated(grant);
                setName('');
              },
            }
          );
        }}
      >
        <label htmlFor={nameId} className="mb-2 block text-body font-semibold text-ink">
          New access
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <input
            id={nameId}
            value={name}
            maxLength={255}
            onChange={(e) => setName(e.target.value)}
            placeholder="Name, e.g. Claude Code"
            className="h-[32px] min-w-[200px] flex-1 rounded-[5px] border border-hairline-strong px-3 text-body text-ink placeholder:text-ink-faint focus:border-ink-subtle focus:outline-none"
          />
          <select
            aria-label="Space the agent works in"
            value={chosenSpace}
            onChange={(e) => setSpaceId(e.target.value)}
            className={cn(selectClass, 'w-[170px]')}
          >
            {spaces.map((space) => (
              <option key={space.id} value={space.id}>
                {space.name}
              </option>
            ))}
            <option value={ALL_SPACES_VALUE}>All my spaces</option>
          </select>
          <select
            aria-label="What the agent may do"
            value={canWrite ? 'write' : 'read'}
            onChange={(e) => setCanWrite(e.target.value === 'write')}
            className={selectClass}
          >
            <option value="write">Read and write</option>
            <option value="read">Read only</option>
          </select>
          <Button type="submit" variant="brand" size="compact" disabled={!canCreate}>
            {createAgent.isPending ? 'Creating...' : 'Create'}
          </Button>
        </div>
        <label className={cn('mt-2 flex w-fit items-center gap-2 text-ui text-ink', !canWrite && 'opacity-60')}>
          <input
            type="checkbox"
            checked={canWrite && canDelete}
            disabled={!canWrite}
            onChange={(e) => setCanDelete(e.target.checked)}
          />
          May delete tasks, sections and projects
        </label>
        <p className="mt-2 text-ui text-ink-muted">
          The token does not expire; revoke it here when it is no longer needed. “All my spaces” also covers the spaces
          you join later, and is not confined by the database to one of them: prefer one space.
        </p>
      </form>
    </Section>
  );
}
