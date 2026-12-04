import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { spacesApi } from '@/lib/api';
import { SpaceMember, SpaceRole } from '@/types';

export function useCreateOrganization() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (name: string) => spacesApi.create(name),
    meta: { errorMessage: "Couldn't create the organization" },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['spaces'] }),
  });
}

/** Rename an organization (its administrators only). The name shows in the sidebar, and agents name spaces by it. */
export function useRenameSpace(spaceId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (name: string) => spacesApi.rename(spaceId, name),
    meta: { errorMessage: "Couldn't rename the organization" },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['spaces'] }),
  });
}

export function useSpaceMembers(spaceId: string, enabled = true) {
  return useQuery({
    queryKey: ['spaces', spaceId, 'members'],
    queryFn: () => spacesApi.members(spaceId),
    enabled,
  });
}

function useMemberMutation<TVariables>(
  spaceId: string,
  mutationFn: (variables: TVariables) => Promise<unknown>,
  errorMessage: string
) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn,
    meta: { errorMessage },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['spaces', spaceId, 'members'] }),
  });
}

/** Add a person by email with a role: a member at once if they have an account, otherwise on their first sign-in. */
export function useAddMember(spaceId: string) {
  return useMemberMutation(
    spaceId,
    ({ email, role }: { email: string; role: SpaceRole }) => spacesApi.addMember(spaceId, email, role),
    "Couldn't add the person"
  );
}

/** Change the role of a member, or the role a person added by email will get on their first sign-in. */
export function useSetMemberRole(spaceId: string) {
  const queryClient = useQueryClient();
  const mutation = useMemberMutation(
    spaceId,
    ({ member, role }: { member: SpaceMember; role: SpaceRole }) =>
      member.user_id
        ? spacesApi.setMemberRole(spaceId, member.user_id, role)
        : spacesApi.setInvitedRole(spaceId, member.email, role),
    "Couldn't change the role"
  );
  // One's own role is part of the list of spaces
  return { ...mutation, refreshSpaces: () => queryClient.invalidateQueries({ queryKey: ['spaces'], exact: true }) };
}

export function useRemoveMember(spaceId: string) {
  return useMemberMutation(spaceId, (userId: string) => spacesApi.removeMember(spaceId, userId), "Couldn't remove the member");
}

export function useCancelInvitation(spaceId: string) {
  return useMemberMutation(spaceId, (email: string) => spacesApi.cancelInvitation(spaceId, email), "Couldn't remove the person");
}
