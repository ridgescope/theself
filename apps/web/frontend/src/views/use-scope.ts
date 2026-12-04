import { useSpace } from '@/contexts/space-context';
import { useProjects } from '@/hooks/use-projects';
import { Project } from '@/types';

/** `{ space }` to add to a task filter of a list that spans spaces when the user has several; empty otherwise. */
export function useScopeFilter(): Record<string, string> {
  const { scope } = useSpace();
  return scope ? { space: scope } : {};
}

/**
 * The space a plain "Add task" of such a list creates in, when it is not the
 * current one: the only space the space filter lets through. A task created
 * elsewhere would not show in the list it was added from.
 */
export function useAddTaskSpace(): string | undefined {
  const { listedSpaces, spaces, otherSpace } = useSpace();
  return listedSpaces.length === 1 && spaces.length > 1 ? otherSpace(listedSpaces[0].id) : undefined;
}

/**
 * The projects such a list groups its tasks by: those of every space while it
 * spans spaces, otherwise `currentSpaceProjects` (what the page already loaded).
 */
export function useScopedProjects(currentSpaceProjects: Project[]): Project[] {
  const { scope } = useSpace();
  const { data } = useProjects(scope);
  return data ?? currentSpaceProjects;
}
