import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { agentsApi } from '@/lib/api';
import { AgentGrantCreate } from '@/types';

const AGENTS_KEY = ['agents'];

/** The agent grants of the signed-in person. */
export function useAgents() {
  return useQuery({ queryKey: AGENTS_KEY, queryFn: agentsApi.list });
}

/** Issue a grant. The answer carries the token, which is shown once and never again. */
export function useCreateAgent() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data: AgentGrantCreate) => agentsApi.create(data),
    meta: { errorMessage: "Couldn't create the access" },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: AGENTS_KEY }),
  });
}

/** Revoke one grant, or several one after another. */
export function useRevokeAgents() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (ids: string[]) => {
      for (const id of ids) await agentsApi.revoke(id);
    },
    meta: { errorMessage: "Couldn't revoke the access" },
    // Also after a failure: some of them may be gone
    onSettled: () => queryClient.invalidateQueries({ queryKey: AGENTS_KEY }),
  });
}
