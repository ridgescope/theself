'use client';

import { useId, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { X } from 'lucide-react';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { useAuth } from '@/hooks/use-auth';
import {
  useAddMember,
  useCancelInvitation,
  useRemoveMember,
  useSetMemberRole,
  useSpaceMembers,
} from '@/hooks/use-spaces';
import { organizationAnchor } from '@/lib/space';
import { Space, SpaceMember, SpaceRole } from '@/types';
import { Section, selectClass } from './section';
import { Button } from '@/components/ui/button';

/** 'owner' is shown as an administrator of the organization. */
const roleLabel = (role: SpaceRole) => (role === 'owner' ? 'Administrator' : 'Member');

function RoleSelect({
  value,
  onChange,
  disabled,
  label,
}: {
  value: SpaceRole;
  onChange: (role: SpaceRole) => void;
  disabled?: boolean;
  label: string;
}) {
  return (
    <select
      aria-label={label}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value as SpaceRole)}
      className={selectClass}
    >
      <option value="member">{roleLabel('member')}</option>
      <option value="owner">{roleLabel('owner')}</option>
    </select>
  );
}
interface MemberRowProps {
  space: Space;
  member: SpaceMember;
  isSelf: boolean;
  /** The only administrator cannot stop being one or leave. */
  isLastAdmin: boolean;
}

function MemberRow({ space, member, isSelf, isLastAdmin }: MemberRowProps) {
  const isAdmin = space.role === 'owner';
  const setRole = useSetMemberRole(space.id);
  const removeMember = useRemoveMember(space.id);
  const cancelInvitation = useCancelInvitation(space.id);
  const queryClient = useQueryClient();
  const router = useRouter();
  const [confirming, setConfirming] = useState(false);
  const canRemove = (isAdmin || isSelf) && !isLastAdmin;

  const remove = () => {
    if (!member.user_id) {
      cancelInvitation.mutate(member.email);
    } else if (isSelf) {
      // Leaving: the organization is gone for this user
      removeMember.mutate(member.user_id, {
        onSuccess: () => {
          queryClient.invalidateQueries({ queryKey: ['spaces'], exact: true });
          router.push('/?view=settings');
        },
      });
    } else {
      removeMember.mutate(member.user_id);
    }
  };

  return (
    <li className="flex items-center gap-3 py-2">
      <div className="min-w-0 flex-1">
        <div className="truncate text-body text-ink">
          {member.name || member.email}
          {isSelf && <span className="text-ink-subtle"> (you)</span>}
        </div>
        <div className="truncate text-caption text-ink-subtle">
          {member.pending ? 'Joins on first sign-in' : member.name ? member.email : null}
        </div>
      </div>
      {isAdmin ? (
        <RoleSelect
          label={`Role of ${member.email}`}
          value={member.role}
          disabled={isLastAdmin || setRole.isPending}
          onChange={(role) =>
            setRole.mutate({ member, role }, { onSuccess: () => isSelf && setRole.refreshSpaces() })
          }
        />
      ) : (
        <span className="w-[140px] shrink-0 text-ui text-ink-subtle">{roleLabel(member.role)}</span>
      )}
      {/* Keeps the roles aligned on the rows that have no button */}
      <div className="flex w-6 shrink-0 justify-center">
        {canRemove && (
          <button
            type="button"
            aria-label={
              member.pending
                ? `Cancel the invitation of ${member.email}`
                : isSelf
                  ? `Leave ${space.name}`
                  : `Remove ${member.email}`
            }
            title={member.pending ? 'Cancel the invitation' : isSelf ? 'Leave' : 'Remove'}
            onClick={() => (member.pending ? remove() : setConfirming(true))}
            className="rounded p-1 text-ink-subtle hover:bg-surface-hover hover:text-ink cursor-pointer"
          >
            <X aria-hidden="true" className="h-4 w-4" />
          </button>
        )}
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={isSelf ? `Leave ${space.name}?` : `Remove ${member.name || member.email}?`}
        description={
          isSelf
            ? 'You will no longer see its projects and tasks. An administrator can add you again.'
            : `They will no longer see the projects and tasks of ${space.name}.`
        }
        confirmLabel={isSelf ? 'Leave' : 'Remove'}
        cancelLabel="Cancel"
        onConfirm={remove}
        variant="destructive"
      />
    </li>
  );
}

/** One organization: its members and their roles; an administrator of it adds, removes and promotes people. */
export function Organization({ space }: { space: Space }) {
  const { user } = useAuth();
  const { data: members = [], isLoading, error } = useSpaceMembers(space.id);
  const addMember = useAddMember(space.id);
  const isAdmin = space.role === 'owner';
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<SpaceRole>('member');
  const emailId = useId();
  const canAdd = /^[^@\s]+@[^@\s]+$/.test(email.trim()) && !addMember.isPending;
  const admins = members.filter((member) => member.role === 'owner' && !member.pending);

  return (
    <Section
      id={organizationAnchor(space.id)}
      title={space.name}
      description={
        isAdmin
          ? 'You are an administrator of this organization: you add and remove people and choose who else administers it. Every member sees all of its projects and tasks.'
          : 'You are a member of this organization. Its administrators add and remove people.'
      }
    >
      {isLoading ? (
        <p className="text-ui text-ink-subtle">Loading...</p>
      ) : error ? (
        <p className="text-ui text-ink-subtle">Couldn&apos;t load the members ({error.message})</p>
      ) : (
        <ul className="divide-y divide-hairline border-y border-hairline">
          {members.map((member) => (
            <MemberRow
              key={member.email}
              space={space}
              member={member}
              isSelf={!!member.user_id && member.user_id === user?.id}
              isLastAdmin={admins.length === 1 && admins[0].email === member.email}
            />
          ))}
        </ul>
      )}

      {isAdmin && (
        <form
          className="mt-5"
          onSubmit={(e) => {
            e.preventDefault();
            if (!canAdd) return;
            addMember.mutate(
              { email: email.trim(), role },
              {
                onSuccess: () => {
                  setEmail('');
                  setRole('member');
                },
              }
            );
          }}
        >
          <label htmlFor={emailId} className="mb-2 block text-body font-semibold text-ink">
            Add a person
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <input
              id={emailId}
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@example.com"
              className="h-[32px] min-w-[200px] flex-1 rounded-[5px] border border-hairline-strong px-3 text-body text-ink placeholder:text-ink-faint focus:border-ink-subtle focus:outline-none"
            />
            <RoleSelect label="Role of the person" value={role} onChange={setRole} />
            <Button type="submit" variant="brand" size="compact" disabled={!canAdd}>
              {addMember.isPending ? 'Adding...' : 'Add'}
            </Button>
          </div>
          <p className="mt-2 text-ui text-ink-muted">
            Use the email of their Google account. No email is sent. Someone who has not signed in yet joins on their
            first sign-in.
          </p>
        </form>
      )}
    </Section>
  );
}
