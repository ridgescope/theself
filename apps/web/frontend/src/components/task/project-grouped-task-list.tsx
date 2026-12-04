'use client';

import { useMemo, useState } from 'react';
import { Task, Project } from '@/types';
import { AddTaskInline } from '@/components/quick-add';
import { useSpace } from '@/contexts/space-context';
import { format, parseISO } from 'date-fns';
import { daysFromToday, todayKey } from '@/lib/dates';
import { useTodayKey } from '@/hooks/use-today';
import { EmptyState } from './empty-state';
import { groupByProject, ProjectGroup } from './group-by-project';
import { ProjectSection } from './project-section';

interface ProjectGroupedTaskListProps {
  tasks: Task[];
  projects: Project[];
  onTaskClick: (task: Task) => void;
  emptyMessage?: string;
  onTaskDragStart?: (e: React.DragEvent, taskId: string) => void;
  /** Called when a task dragged out of the Ongoing lane is dropped on a project section. */
  onOngoingTaskDropped?: (taskId: string) => void;
  /** Which `yyyy-MM-dd` date a task is grouped under; defaults to its due date. */
  getTaskDate?: (task: Task) => string | null;
  /** When set, tasks without a date are shown in a last group with this heading instead of being skipped. */
  undatedLabel?: string;
  /** Schedule value (see lib/dates) given to tasks added in the undated group; without it that group has no "Add task". */
  undatedAddValue?: string;
  dateOrder?: 'asc' | 'desc';
  /** Show past-dated tasks under today's header. Ignored when `separateOverdueGroup` is set. */
  collapseOverdueIntoToday?: boolean;
  /** Show past-dated tasks in one "Overdue" group pinned to the top. */
  separateOverdueGroup?: boolean;
  showAddTask?: boolean;
  completedStyle?: 'default' | 'green';
}

const OVERDUE_KEY = '__overdue__';
const UNDATED_KEY = '__undated__';

interface DateGroup {
  /** `yyyy-MM-dd`, or OVERDUE_KEY for the synthetic Overdue group. */
  date: string;
  label: string;
  projectGroups: ProjectGroup[];
}

const defaultDateAccessor = (t: Task) => t.due_date;

function formatDateHeader(dateStr: string): string {
  if (dateStr === OVERDUE_KEY) {
    return 'Overdue';
  }
  const date = parseISO(dateStr);
  const dayName = format(date, 'EEEE');
  const days = daysFromToday(dateStr);

  if (days === 0) {
    return `${format(date, 'd MMM')} · Today · ${dayName}`;
  }
  if (days === 1) {
    return `${format(date, 'd MMM')} · Tomorrow · ${dayName}`;
  }
  if (days === -1) {
    return `${format(date, 'd MMM')} · Yesterday · ${dayName}`;
  }
  // Spell out the year for other years, so a long history is unambiguous
  const thisYear = dateStr.slice(0, 4) === todayKey().slice(0, 4);
  const dayAndMonth = thisYear ? format(date, 'd MMM') : format(date, 'd MMM yyyy');
  return `${dayAndMonth} · ${dayName}`;
}

/** Tasks grouped by date, then by project within each date. */
export function ProjectGroupedTaskList({
  tasks,
  projects,
  onTaskClick,
  emptyMessage = 'No tasks',
  onTaskDragStart,
  onOngoingTaskDropped,
  getTaskDate,
  undatedLabel,
  undatedAddValue,
  dateOrder = 'asc',
  collapseOverdueIntoToday = true,
  separateOverdueGroup = false,
  showAddTask = true,
  completedStyle = 'default',
}: ProjectGroupedTaskListProps) {
  // Key of the single add-task form that is open, if any.
  const [activeAddTaskKey, setActiveAddTaskKey] = useState<string | null>(null);
  const dateAccessor = getTaskDate ?? defaultDateAccessor;
  const { spaces, current, listedSpaces, otherSpace } = useSpace();

  const projectAddKey = (date: string, groupKey: string) => `proj:${date}:${groupKey}`;
  const dateAddKey = (date: string) => `date:${date}`;
  const addTaskState = (key: string) => ({
    open: activeAddTaskKey === key,
    onOpenChange: (open: boolean) => setActiveAddTaskKey(open ? key : null),
  });

  const todayStr = useTodayKey();
  // These lists span spaces (Today, Upcoming): under a filter on one space, new tasks go there
  const addTaskSpace = listedSpaces.length === 1 && spaces.length > 1 ? otherSpace(listedSpaces[0].id) : undefined;
  const groups = useMemo(() => {
    const spaceNames = { spaces, currentId: current.id };

    // Group by date; undated tasks are skipped unless the caller asked for an undated group.
    const tasksByDate = new Map<string, Task[]>();
    const undatedTasks: Task[] = [];
    tasks.forEach((task) => {
      const taskDateStr = dateAccessor(task);
      if (!taskDateStr) {
        undatedTasks.push(task);
        return;
      }

      // Keys are yyyy-MM-dd, so they compare as dates
      const isOverdue = taskDateStr < todayStr;
      let groupKey = taskDateStr;
      if (isOverdue && separateOverdueGroup) {
        groupKey = OVERDUE_KEY;
      } else if (isOverdue && collapseOverdueIntoToday) {
        groupKey = todayStr;
      }

      const group = tasksByDate.get(groupKey);
      if (group) {
        group.push(task);
      } else {
        tasksByDate.set(groupKey, [task]);
      }
    });

    // Sort dates; the overdue group always pins to the top.
    const sortedDates = Array.from(tasksByDate.keys())
      .filter((d) => d !== OVERDUE_KEY)
      .sort();
    if (dateOrder === 'desc') sortedDates.reverse();
    if (tasksByDate.has(OVERDUE_KEY)) {
      sortedDates.unshift(OVERDUE_KEY);
    }

    const dateGroups = sortedDates.map((date): DateGroup => ({
      date,
      label: formatDateHeader(date),
      projectGroups: groupByProject(tasksByDate.get(date)!, projects, spaceNames),
    }));
    if (undatedLabel && undatedTasks.length > 0) {
      dateGroups.push({
        date: UNDATED_KEY,
        label: undatedLabel,
        projectGroups: groupByProject(undatedTasks, projects, spaceNames),
      });
    }
    return dateGroups;
  }, [tasks, projects, spaces, current.id, dateAccessor, dateOrder, collapseOverdueIntoToday, separateOverdueGroup, undatedLabel, todayStr]);

  if (groups.length === 0) {
    return <EmptyState message={emptyMessage} />;
  }

  return (
    <div className="space-y-6">
      {groups.map((dateGroup) => {
        // No "Add task" in the synthetic Overdue group: it has no date to prefill.
        const addValue = dateGroup.date === UNDATED_KEY ? undatedAddValue : dateGroup.date;
        const canAddTask = showAddTask && dateGroup.date !== OVERDUE_KEY && !!addValue;
        return (
          <div key={dateGroup.date}>
            <div className="text-sm font-semibold mb-3 text-gray-700">
              {dateGroup.label}
            </div>

            <div className="space-y-4 ml-2">
              {dateGroup.projectGroups.map((projectGroup) => (
                <ProjectSection
                  key={projectGroup.key}
                  group={projectGroup}
                  onTaskClick={onTaskClick}
                  completedStyle={completedStyle}
                  onTaskDragStart={onTaskDragStart}
                  onOngoingTaskDropped={onOngoingTaskDropped}
                  addTask={
                    canAddTask
                      ? {
                          ...addTaskState(projectAddKey(dateGroup.date, projectGroup.key)),
                          defaultDueDate: addValue,
                        }
                      : undefined
                  }
                />
              ))}
            </div>

            {/* Per-date fallback "Add task" with no project prefilled */}
            {canAddTask && (
              <AddTaskInline
                className="ml-2"
                defaultDueDate={addValue}
                defaultSpaceId={addTaskSpace}
                {...addTaskState(dateAddKey(dateGroup.date))}
              />
            )}
          </div>
        );
      })}
    </div>
  );
}
