import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSpace } from '@/contexts/space-context';
import { labelsApi } from '@/lib/api';
import { invalidateTaskData } from '@/hooks/use-tasks';
import { LabelWithCount } from '@/types';

/**
 * Labels of the current space, or of `space` (a space id or ALL_SPACES): those of the space itself and those of
 * its projects (`project_id`). With `projectId`, only the labels a task of that project can carry: the space's,
 * the project's and those of the project above it ('inbox': a task outside projects, so the space's alone).
 */
export function useLabels(space?: string, projectId?: string) {
  const { current } = useSpace();
  const spaceId = space ?? current.id;

  return useQuery({
    queryKey: projectId ? ['labels', spaceId, projectId] : ['labels', spaceId],
    queryFn: () => labelsApi.list(spaceId, projectId),
  });
}

/** Changes of the labels of a space or of one of its projects (their settings). Tasks show their labels, so they are refreshed too. */
export function useEditLabels(spaceId: string) {
  const queryClient = useQueryClient();
  const settled = () => {
    queryClient.invalidateQueries({ queryKey: ['labels'] });
    invalidateTaskData(queryClient);
  };
  const setList = (change: (list: LabelWithCount[]) => LabelWithCount[]) =>
    queryClient.setQueryData<LabelWithCount[]>(['labels', spaceId], (list) => (list ? change(list) : list));

  return {
    create: useMutation({
      mutationFn: (data: { name: string; color: string; project_id: string | null }) => labelsApi.create(data, spaceId),
      meta: { errorMessage: "Couldn't add the label" },
      onSettled: settled,
    }),
    update: useMutation({
      mutationFn: ({ id, ...data }: { id: string; name?: string; color?: string }) => labelsApi.update(id, data, spaceId),
      meta: { errorMessage: "Couldn't save the label" },
      onMutate: ({ id, ...data }) => setList((list) => list.map((label) => (label.id === id ? { ...label, ...data } : label))),
      onSettled: settled,
    }),
    remove: useMutation({
      mutationFn: (id: string) => labelsApi.delete(id, spaceId),
      meta: { errorMessage: "Couldn't delete the label" },
      onSettled: settled,
    }),
  };
}
