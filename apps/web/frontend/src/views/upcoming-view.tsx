'use client';

import { useMemo, useState } from 'react';
import { useTasks } from '@/hooks/use-tasks';
import { ProjectGroupedTaskList } from '@/components/task';
import { parseISO } from 'date-fns';
import { Task } from '@/types';
import { SOMEDAY } from '@/lib/dates';
import { useTodayKey } from '@/hooks/use-today';
import { useFilterBySpaceAndProject } from '@/contexts/project-filter-context';
import { ViewProps } from './types';
import { TaskViewLayout } from './task-view-layout';
import { useDatedAndOverdueTasks, withOverdue } from './use-dated-tasks';
import { useScopedProjects, useScopeFilter } from './use-scope';

// Stable fallback so the memo below does not recompute on every render while loading.
const EMPTY_TASKS: Task[] = [];

export function UpcomingView({ projects, onTaskClick }: ViewProps) {
  const [showCompleted, setShowCompleted] = useState(false);
  const scopeFilter = useScopeFilter();
  const todayStr = useTodayKey();
  const scopedProjects = useScopedProjects(projects);

  const { datedQuery, overdueQuery, dated, overdue } = useDatedAndOverdueTasks(showCompleted);

  // Someday tasks: scheduled without a date, listed after every dated group
  const somedayParams: Record<string, string> = { someday: 'true', deleted: 'false', ...scopeFilter };
  if (!showCompleted) somedayParams.completed = 'false';
  const somedayQuery = useTasks(somedayParams);
  const somedayTasks = somedayQuery.data ?? EMPTY_TASKS;

  const combinedTasks = useMemo(() => {
    // Keys are yyyy-MM-dd, so they compare as dates
    const combined = withOverdue(dated.filter((t) => !!t.due_date && t.due_date >= todayStr), overdue);
    combined.sort((a, b) => {
      const dateDiff = parseISO(a.due_date!).getTime() - parseISO(b.due_date!).getTime();
      if (dateDiff !== 0) return dateDiff;
      return (a.priority ?? 4) - (b.priority ?? 4);
    });
    const someday = [...somedayTasks].sort((a, b) => (a.priority ?? 4) - (b.priority ?? 4));
    return [...combined, ...someday];
  }, [dated, overdue, somedayTasks, todayStr]);
  const tasks = useFilterBySpaceAndProject(combinedTasks);

  return (
    <TaskViewLayout
      title="Upcoming"
      queries={[datedQuery, overdueQuery, somedayQuery]}
      tasks={tasks}
      showCompleted={showCompleted}
      onShowCompletedChange={setShowCompleted}
      projectFilter
      spaceFilter
    >
      <ProjectGroupedTaskList
        tasks={tasks}
        projects={scopedProjects}
        onTaskClick={onTaskClick}
        emptyMessage="No upcoming tasks"
        separateOverdueGroup
        collapseOverdueIntoToday={false}
        undatedLabel="Someday"
        undatedAddValue={SOMEDAY}
      />
    </TaskViewLayout>
  );
}
