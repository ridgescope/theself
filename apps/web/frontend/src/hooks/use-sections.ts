import { QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSpace } from '@/contexts/space-context';
import { sectionsApi } from '@/lib/api';
import { invalidateTaskData } from '@/hooks/use-tasks';
import { Project, Section } from '@/types';

/** Every section of every project of the current space, in order within each project. */
export function useSections() {
  const { current } = useSpace();

  return useQuery({
    queryKey: ['sections', current.id],
    queryFn: () => sectionsApi.list(current.id),
  });
}

// A section change names the space the section (or its project) is in, read
// from the cached lists. It must not rely on "the current space": that changes
// as soon as the user opens a project of another space, which can be before a
// request made in the previous view is sent.

function spaceOfSection(queryClient: QueryClient, id: string): string | undefined {
  return queryClient
    .getQueriesData<Section[]>({ queryKey: ['sections'] })
    .flatMap(([, list]) => list ?? [])
    .find((section) => section.id === id)?.space_id;
}

function spaceOfProject(queryClient: QueryClient, id: string): string | undefined {
  return queryClient
    .getQueriesData<Project[]>({ queryKey: ['projects'] })
    .flatMap(([, list]) => list ?? [])
    .find((project) => project.id === id)?.space_id;
}

export function useCreateSection() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data: { name: string; project_id: string }) =>
      sectionsApi.create(data, spaceOfProject(queryClient, data.project_id)),
    meta: { errorMessage: "Couldn't add section" },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['sections'] }),
  });
}

/** Rename or collapse a section. The cache is updated immediately and rolled back if the request fails. */
export function useUpdateSection() {
  const queryClient = useQueryClient();
  const { current } = useSpace();
  const spaceId = current.id;
  const queryKey = ['sections', spaceId];

  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: { name?: string; collapsed?: boolean } }) =>
      sectionsApi.update(id, data, spaceOfSection(queryClient, id) ?? spaceId),
    meta: { errorMessage: "Couldn't save section" },
    onMutate: async ({ id, data }) => {
      await queryClient.cancelQueries({ queryKey });
      const previous = queryClient.getQueryData<Section[]>(queryKey);
      if (previous) {
        queryClient.setQueryData<Section[]>(
          queryKey,
          previous.map((section) => (section.id === id ? { ...section, ...data } : section))
        );
      }
      return { previous };
    },
    onError: (_error, _variables, context) => {
      if (context?.previous) {
        queryClient.setQueryData(queryKey, context.previous);
      }
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['sections'] }),
  });
}

export function useDeleteSection() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => sectionsApi.delete(id, spaceOfSection(queryClient, id)),
    meta: { errorMessage: "Couldn't delete section" },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sections'] });
      // Deleting a section deletes its tasks, which changes project and label counts too.
      invalidateTaskData(queryClient, { counts: true });
    },
  });
}
