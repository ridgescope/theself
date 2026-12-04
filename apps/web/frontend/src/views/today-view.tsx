'use client';

import { useMemo, useState } from 'react';
import { useTaskPositionsInSpaces, useDeleteTaskPosition } from '@/hooks/use-tasks';
import { ProjectGroupedTaskList, OngoingSection } from '@/components/task';
import { useTodayKey } from '@/hooks/use-today';
import { useFilterBySpaceAndProject } from '@/contexts/project-filter-context';
import { ViewProps } from './types';
import { TaskViewLayout } from './task-view-layout';
import { useSpace } from '@/contexts/space-context';
import { useDatedAndOverdueTasks, withOverdue } from './use-dated-tasks';
import { useScopedProjects } from './use-scope';

export function TodayView({ projects, onTaskClick }: ViewProps) {
  const [showCompleted, setShowCompleted] = useState(false);
  const { listedSpaces } = useSpace();
  const scopedProjects = useScopedProjects(projects);
  const todayStr = useTodayKey();
  const { datedQuery, overdueQuery, dated, overdue } = useDatedAndOverdueTasks(showCompleted);

  // The Ongoing lane holds tasks of the spaces the list shows; each space stores the positions of its own tasks
  const laneSpaceIds = useMemo(
    () => listedSpaces.map((space) => space.id),
    [listedSpaces]
  );
  const ongoingPositions = useTaskPositionsInSpaces('ongoing', 'ongoing', laneSpaceIds);

  const ongoingTaskIds = useMemo(
    () => ongoingPositions.map(p => p.task_id),
    [ongoingPositions]
  );

  // Today's tasks, then the overdue ones
  const combinedTasks = useMemo(
    () => withOverdue(dated.filter((t) => t.due_date === todayStr), overdue),
    [dated, overdue, todayStr]
  );
  const allRelevantTasks = useFilterBySpaceAndProject(combinedTasks);

  // Split: ongoing vs project-grouped
  const ongoingSet = useMemo(() => new Set(ongoingTaskIds), [ongoingTaskIds]);
  const projectGroupTasks = useMemo(
    () => allRelevantTasks.filter(t => !ongoingSet.has(t.id)),
    [allRelevantTasks, ongoingSet]
  );

  const deletePosition = useDeleteTaskPosition();

  const handleTaskDragStart = (e: React.DragEvent, taskId: string) => {
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', taskId);
    e.dataTransfer.setData('application/source', 'project');
  };

  // A task dragged out of the Ongoing lane onto a project section leaves the lane.
  const handleOngoingTaskDropped = (taskId: string) => {
    deletePosition.mutate({
      id: taskId,
      contextType: 'ongoing',
      contextKey: 'ongoing',
    });
  };

  return (
    <TaskViewLayout
      title="Today"
      queries={[datedQuery, overdueQuery]}
      tasks={allRelevantTasks}
      showCompleted={showCompleted}
      onShowCompletedChange={setShowCompleted}
      projectFilter
      spaceFilter
    >
      <OngoingSection
        tasks={allRelevantTasks}
        ongoing={ongoingPositions}
        onTaskClick={onTaskClick}
      />
      <ProjectGroupedTaskList
        tasks={projectGroupTasks}
        projects={scopedProjects}
        onTaskClick={onTaskClick}
        emptyMessage="No tasks for today"
        onTaskDragStart={handleTaskDragStart}
        onOngoingTaskDropped={handleOngoingTaskDropped}
      />
    </TaskViewLayout>
  );
}
