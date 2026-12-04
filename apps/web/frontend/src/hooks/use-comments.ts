import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { commentsApi } from '@/lib/api';
import { invalidateTaskData, OPEN_TASK_POLL_MS, SEE_OTHERS_CHANGES_ON_FOCUS, spaceOfTask } from '@/hooks/use-tasks';

/**
 * The comments of the task on screen. Agents write there while the card is
 * open, so the list is asked for again every half a minute and on coming back
 * to the window. Requests go to the space of the task (`spaceOfTask`).
 */
export function useComments(taskId: string) {
  const queryClient = useQueryClient();

  return useQuery({
    queryKey: ['comments', taskId],
    queryFn: () => commentsApi.list(taskId, spaceOfTask(queryClient, taskId)),
    refetchOnWindowFocus: SEE_OTHERS_CHANGES_ON_FOCUS,
    refetchInterval: OPEN_TASK_POLL_MS,
  });
}

function useCommentMutation<TVariables>(
  taskId: string,
  mutationFn: (variables: TVariables, space: string | undefined) => Promise<unknown>,
  errorMessage: string
) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (variables: TVariables) => mutationFn(variables, spaceOfTask(queryClient, taskId)),
    meta: { errorMessage },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['comments', taskId] });
      // The lists show how many comments a task has
      invalidateTaskData(queryClient);
    },
  });
}

export function useAddComment(taskId: string) {
  return useCommentMutation(taskId, (body: string, space) => commentsApi.create(taskId, body, space), "Couldn't add the comment");
}

/** Only the author of a comment can delete it; the server refuses anyone else. */
export function useDeleteComment(taskId: string) {
  return useCommentMutation(taskId, (id: string, space) => commentsApi.delete(taskId, id, space), "Couldn't delete the comment");
}
