'use client';

import { useState } from 'react';
import { toast } from 'sonner';
import { EmptyState } from '@/components/task/empty-state';
import { useProjects } from '@/hooks/use-projects';
import { useSections } from '@/hooks/use-sections';
import { useLabels } from '@/hooks/use-labels';
import { useStatuses } from '@/hooks/use-statuses';
import { useMoveTask, useTaskLists } from '@/hooks/use-tasks';
import { projectPath } from '@/lib/projects';
import { Project, Section, Task } from '@/types';
import { FilteredTaskView } from './filtered-task-view';
import { ProjectDescription } from './project-description';
import { ProjectTasks } from './project-tasks';
import { NO_FILTER, ProjectTaskFilter, TaskFilter, isFiltering, passes } from './project-task-filter';
import { TaskViewLayout } from './task-view-layout';
import { ViewProps } from './types';
import { useTaskDrag } from './use-task-drag';
import { ViewHeader } from './view-header';

interface ProjectViewProps extends ViewProps {
  projectId: string;
}

export function ProjectView({ projects, onTaskClick, projectId }: ProjectViewProps) {
  const project = projects.find((p) => p.id === projectId);
  const { isSuccess: projectsLoaded } = useProjects();

  if (!project && projectsLoaded) {
    // Deleted, or a link into a space the user has left. No "Add task": there is no such project to add to.
    return (
      <>
        <ViewHeader title="Project" taskCount={0} />
        <EmptyState message="This project no longer exists" />
      </>
    );
  }
  if (!project) {
    // The project list has not loaded yet: a plain list of whatever the id returns.
    return (
      <FilteredTaskView
        title="Project"
        filter={{ project_id: projectId }}
        onTaskClick={onTaskClick}
        showProject={false}
        addTask={{ defaultProjectId: projectId }}
      />
    );
  }

  return (
    <ProjectBoard
      // Per-project state ("Show completed", the open add-task form) starts over on another project.
      key={projectId}
      project={project}
      // `projects` is in display order, so the subprojects are already in sidebar order.
      subprojects={projects.filter((p) => p.parent_id === projectId)}
      projects={projects}
      onTaskClick={onTaskClick}
    />
  );
}

const NO_SECTIONS: Section[] = [];

interface ProjectBoardProps {
  project: Project;
  subprojects: Project[];
  projects: Project[];
  onTaskClick: (task: Task) => void;
}

/**
 * A project page: the project's tasks and sections under the view header,
 * then every subproject as a block with the same kind of header
 * ("Parent / Child", count, "Select all", "Show completed") and its own
 * tasks and sections. Tasks can be dragged anywhere on the page.
 */
function ProjectBoard({ project, subprojects, projects, onTaskClick }: ProjectBoardProps) {
  // Ids of the projects (the parent or a subproject) whose completed tasks are shown.
  const [showCompletedIds, setShowCompletedIds] = useState<ReadonlySet<string>>(new Set());
  // Key of the task group whose add-task form is open; only one is open at a time.
  const [activeAddTaskKey, setActiveAddTaskKey] = useState<string | null>(null);

  const blocks = [project, ...subprojects];
  const taskQueries = useTaskLists(
    blocks.map((block) => ({
      deleted: 'false',
      project_id: block.id,
      ...(showCompletedIds.has(block.id) ? {} : { completed: 'false' }),
    }))
  );
  const sectionsQuery = useSections();
  const allSections = sectionsQuery.data ?? NO_SECTIONS;

  // Which of the page's tasks are shown; starts over on another project (the board is keyed by it)
  const [filter, setFilter] = useState<TaskFilter>(NO_FILTER);
  const filtering = isFiltering(filter);
  const { data: statuses = [] } = useStatuses();
  const { data: spaceLabels = [] } = useLabels();
  // What a task on this page can carry: the labels of the space, of this project, of the one above and of the ones below
  const levels = new Set([project.id, project.parent_id, ...subprojects.map((sub) => sub.id)]);
  const labels = spaceLabels.filter((label) => label.project_id === null || levels.has(label.project_id));

  const moveTask = useMoveTask();
  const drag = useTaskDrag((move) => {
    // A place in a list is a place among all of its tasks, and only some of them are on screen
    if (filtering) toast.message('Clear the filter to move tasks');
    else moveTask.mutate(move);
  });

  const collapsedIds = new Set(allSections.filter((section) => section.collapsed).map((section) => section.id));
  const data = blocks.map((block, index) => {
    const all = taskQueries[index].data ?? [];
    const tasks = filtering ? all.filter((task) => passes(task, filter)) : all;
    return {
      block,
      tasks,
      // Bulk selection covers only what is on screen: not the tasks of collapsed sections.
      visibleTasks: tasks.filter((task) => !task.section_id || !collapsedIds.has(task.section_id)),
      sections: allSections.filter((section) => section.project_id === block.id),
    };
  });
  const [own, ...children] = data;

  const setShowCompleted = (id: string) => (show: boolean) =>
    setShowCompletedIds((prev) => {
      const next = new Set(prev);
      if (show) {
        next.add(id);
      } else {
        next.delete(id);
      }
      return next;
    });

  const renderTasks = ({ block, tasks, sections }: (typeof data)[number]) => (
    <ProjectTasks
      project={block}
      tasks={tasks}
      sections={sections}
      onTaskClick={onTaskClick}
      drag={drag}
      activeAddTaskKey={activeAddTaskKey}
      onActiveAddTaskKeyChange={setActiveAddTaskKey}
    />
  );

  return (
    <TaskViewLayout
      title={project.name}
      queries={[...taskQueries, sectionsQuery]}
      tasks={own.visibleTasks}
      taskCount={own.tasks.length}
      sectionTasks={children.flatMap((child) => child.visibleTasks)}
      showCompleted={showCompletedIds.has(project.id)}
      onShowCompletedChange={setShowCompleted(project.id)}
    >
      <ProjectDescription project={project} />
      <ProjectTaskFilter filter={filter} onChange={setFilter} statuses={statuses} labels={labels} />
      {renderTasks(own)}

      {children.map((child) => (
        <section key={child.block.id} className="mt-10">
          <ViewHeader
            headingLevel={2}
            title={projectPath(child.block, projects)}
            taskCount={child.tasks.length}
            showCompleted={showCompletedIds.has(child.block.id)}
            onShowCompletedChange={setShowCompleted(child.block.id)}
            allTaskIds={child.visibleTasks.map((task) => task.id)}
          />
          {renderTasks(child)}
        </section>
      ))}
    </TaskViewLayout>
  );
}
