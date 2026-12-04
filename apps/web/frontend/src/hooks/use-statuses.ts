import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSpace } from '@/contexts/space-context';
import { statusesApi } from '@/lib/api';
import { invalidateTaskData } from '@/hooks/use-tasks';
import { Status } from '@/types';

/** Statuses of the current space, or of `space` (a space id), in their order. */
export function useStatuses(space?: string) {
  const { current } = useSpace();
  const spaceId = space ?? current.id;

  return useQuery({
    queryKey: ['statuses', spaceId],
    queryFn: () => statusesApi.list(spaceId),
    staleTime: 60_000,
  });
}

/**
 * Changes of a space's list of statuses (its settings). Tasks show the name and
 * colour of their status, so every change of the list refreshes the tasks too.
 */
export function useEditStatuses(spaceId: string) {
  const queryClient = useQueryClient();
  const settled = () => {
    queryClient.invalidateQueries({ queryKey: ['statuses'] });
    invalidateTaskData(queryClient);
  };
  const setList = (change: (list: Status[]) => Status[]) =>
    queryClient.setQueryData<Status[]>(['statuses', spaceId], (list) => (list ? change(list) : list));

  return {
    create: useMutation({
      mutationFn: (data: { name: string; color: string }) => statusesApi.create(data, spaceId),
      meta: { errorMessage: "Couldn't add the status" },
      onSettled: settled,
    }),
    update: useMutation({
      mutationFn: ({ id, ...data }: { id: string; name?: string; color?: string }) => statusesApi.update(id, data, spaceId),
      meta: { errorMessage: "Couldn't save the status" },
      onMutate: ({ id, ...data }) => setList((list) => list.map((status) => (status.id === id ? { ...status, ...data } : status))),
      onSettled: settled,
    }),
    remove: useMutation({
      mutationFn: (id: string) => statusesApi.delete(id, spaceId),
      meta: { errorMessage: "Couldn't delete the status" },
      onSettled: settled,
    }),
    reorder: useMutation({
      mutationFn: (ids: string[]) => statusesApi.reorder(ids, spaceId),
      meta: { errorMessage: "Couldn't reorder the statuses" },
      onMutate: (ids) => setList((list) => ids.flatMap((id) => list.filter((status) => status.id === id))),
      onSettled: settled,
    }),
  };
}
