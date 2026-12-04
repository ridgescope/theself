import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSpace } from '@/contexts/space-context';
import { projectsApi } from '@/lib/api';
import { invalidateTaskData } from '@/hooks/use-tasks';
import { moveProject } from '@/lib/projects';
import { Project, ProjectCreate } from '@/types';

/**
 * Projects of the current space, or of `space` (a space id, or ALL_SPACES for every space of the user).
 * `enabled: false`: nothing is loaded.
 */
export function useProjects(space?: string, { enabled = true }: { enabled?: boolean } = {}) {
  const { current } = useSpace();
  const spaceId = space ?? current.id;

  return useQuery({
    queryKey: ['projects', spaceId],
    queryFn: () => projectsApi.list(spaceId),
    enabled,
  });
}

// The mutations below work on the projects of `space`, by default the current space.

export function useCreateProject(space?: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data: ProjectCreate) => projectsApi.create(data, space),
    meta: { errorMessage: "Couldn't add project" },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['projects'] });
    },
  });
}

export function useUpdateProject(space?: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: { name?: string; description?: string | null } }) =>
      projectsApi.update(id, data, space),
    meta: { errorMessage: "Couldn't save project" },
    // Shown at once; the refetch below puts back what the server has if the request failed
    onMutate: ({ id, data }) => {
      queryClient.setQueriesData<Project[]>({ queryKey: ['projects'] }, (list) =>
        list?.map((project) => (project.id === id ? { ...project, ...data } : project))
      );
    },
    onError: () => {
      queryClient.invalidateQueries({ queryKey: ['projects'] });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['projects'] });
      // Tasks carry a denormalised project_name.
      invalidateTaskData(queryClient);
    },
  });
}

export function useDeleteProject(space?: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => projectsApi.delete(id, space),
    meta: { errorMessage: "Couldn't delete project" },
    onSuccess: () => {
      // Deleting a project deletes its tasks, which changes label counts too.
      invalidateTaskData(queryClient, { counts: true });
      queryClient.invalidateQueries({ queryKey: ['sections'] });
    },
  });
}

/** Move a project to a place in the project tree: a parent (null: top level) and an index among its new siblings. */
export function useMoveProject(space?: string) {
  const queryClient = useQueryClient();
  const { current } = useSpace();
  const queryKey = ['projects', space ?? current.id];

  return useMutation({
    mutationFn: ({ id, parentId, index }: { id: string; parentId: string | null; index: number }) =>
      projectsApi.move(id, parentId, index, space),
    meta: { errorMessage: "Couldn't move the project" },
    // The list shows the new place at once; a failed move puts the old list back.
    onMutate: async ({ id, parentId, index }) => {
      await queryClient.cancelQueries({ queryKey });
      const previous = queryClient.getQueryData<Project[]>(queryKey);
      if (previous) {
        queryClient.setQueryData<Project[]>(queryKey, moveProject(previous, id, parentId, index));
      }
      return { previous };
    },
    onError: (_error, _move, context) => {
      if (context?.previous) {
        queryClient.setQueryData(queryKey, context.previous);
      }
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['projects'] });
    },
  });
}
