import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { ApiError } from '@/lib/api';

/**
 * "Space not found" is the answer for a space the user is no longer a member
 * of (removed while the page was open). The list of spaces is then loaded
 * again: the space leaves the sidebar and the space filter, and a view that
 * was showing it falls back to the personal space.
 */
function noticeLostSpace(error: unknown) {
  // A change of several tasks reports how many failed and carries the answer itself as its cause
  const answer = error instanceof Error && error.cause instanceof ApiError ? error.cause : error;
  if (answer instanceof ApiError && answer.status === 404 && answer.message === 'Space not found') {
    queryClient.invalidateQueries({ queryKey: ['spaces'], exact: true });
  }
}

export const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({ onError: noticeLostSpace }),
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60, // 1 minute
      refetchOnWindowFocus: false,
    },
  },
  // Every failed mutation is reported here, so no mutation can fail silently.
  // A mutation can set `meta.errorMessage` to give the toast a specific title.
  mutationCache: new MutationCache({
    onError: (error, _variables, _context, mutation) => {
      noticeLostSpace(error);
      // 401 already redirects to /login in fetchApi.
      if (error instanceof ApiError && error.status === 401) return;
      // The caller deals with this answer itself (an edit conflict is resolved in the task card)
      if (error instanceof ApiError && mutation.meta?.handledStatus === error.status) return;
      const title = mutation.meta?.errorMessage;
      toast.error(typeof title === 'string' ? title : 'Something went wrong', {
        description: error.message,
      });
    },
  }),
});
