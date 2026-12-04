import { useState } from 'react';
import { useCreateTask } from '@/hooks/use-tasks';
import { SOMEDAY } from '@/lib/dates';

interface UseAddTaskFormOptions {
  defaultProjectId?: string;
  /** Section of `defaultProjectId` the task is created in, as long as that project stays chosen. */
  defaultSectionId?: string;
  /** Space of `defaultProjectId` (or of the Inbox the task goes to), when it is not the current one. */
  defaultSpaceId?: string;
  /** A `yyyy-MM-dd` date or SOMEDAY. */
  defaultDueDate?: string;
  /**
   * true: after a successful submit only the text is cleared, so several tasks
   * can be entered in a row with the same date/priority/project (inline form).
   * false: every field returns to its default (modal form).
   */
  keepFieldsAfterSubmit: boolean;
  onSubmitted?: () => void;
}

/** State and submit logic shared by the inline and modal add-task forms. */
export function useAddTaskForm({
  defaultProjectId = '',
  defaultSectionId,
  defaultSpaceId,
  defaultDueDate = '',
  keepFieldsAfterSubmit,
  onSubmitted,
}: UseAddTaskFormOptions) {
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [dueDate, setDueDate] = useState(defaultDueDate);
  const [priority, setPriority] = useState<number | undefined>(undefined);
  // Where the task goes: a project (or '' for Inbox) and the space it is in (undefined: the current space)
  const [projectId, setProjectId] = useState(defaultProjectId);
  const [spaceId, setSpaceId] = useState(defaultSpaceId);
  const setProject = (nextProjectId: string, nextSpaceId: string | undefined) => {
    setProjectId(nextProjectId);
    setSpaceId(nextSpaceId);
  };

  // The form can stay open while its context changes (e.g. navigating from one
  // project to another): follow the new defaults instead of submitting into the old ones.
  const [appliedDefaults, setAppliedDefaults] = useState({ defaultProjectId, defaultSpaceId, defaultDueDate });
  if (
    appliedDefaults.defaultProjectId !== defaultProjectId ||
    appliedDefaults.defaultSpaceId !== defaultSpaceId ||
    appliedDefaults.defaultDueDate !== defaultDueDate
  ) {
    setAppliedDefaults({ defaultProjectId, defaultSpaceId, defaultDueDate });
    setProject(defaultProjectId, defaultSpaceId);
    setDueDate(defaultDueDate);
  }

  const createTask = useCreateTask();
  const canSubmit = title.trim().length > 0 && !createTask.isPending;

  const submit = () => {
    if (!canSubmit) return;

    createTask.mutate(
      {
        space_id: spaceId,
        title: title.trim(),
        description: description.trim() || undefined,
        ...(dueDate === SOMEDAY ? { someday: true } : { due_date: dueDate || undefined }),
        priority,
        project_id: projectId || undefined,
        section_id: projectId === defaultProjectId ? defaultSectionId : undefined,
      },
      {
        onSuccess: () => {
          setTitle('');
          setDescription('');
          if (!keepFieldsAfterSubmit) {
            setDueDate(defaultDueDate);
            setPriority(undefined);
            setProject(defaultProjectId, defaultSpaceId);
          }
          onSubmitted?.();
        },
      }
    );
  };

  return {
    title,
    setTitle,
    description,
    setDescription,
    dueDate,
    setDueDate,
    priority,
    setPriority,
    projectId,
    spaceId,
    setProject,
    isPending: createTask.isPending,
    canSubmit,
    submit,
  };
}
