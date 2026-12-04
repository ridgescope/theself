'use client';

import { useId } from 'react';
import { SquareCheckbox } from '@/components/task';
import { useTaskSelection } from '@/contexts/task-selection-context';
import { ProjectFilter, SpaceFilter } from './project-filter';

interface ViewHeaderProps {
  title: string;
  taskCount: number;
  showCompleted?: boolean;
  /** The "Show completed" toggle is rendered only when this is provided. */
  onShowCompletedChange?: (show: boolean) => void;
  allTaskIds?: string[];
  /** Show the project filter control. */
  projectFilter?: boolean;
  /** Show the space filter (lists that span spaces); hidden while the user has one space. */
  spaceFilter?: boolean;
  /** 2 for the header of a section below the view's own header (same look, lower heading level). */
  headingLevel?: 1 | 2;
}

export function ViewHeader({
  title,
  taskCount,
  showCompleted = false,
  onShowCompletedChange,
  allTaskIds = [],
  projectFilter = false,
  spaceFilter = false,
  headingLevel = 1,
}: ViewHeaderProps) {
  const { isAllSelected, selectAll, selectedIds } = useTaskSelection();
  const allSelected = allTaskIds.length > 0 && isAllSelected(allTaskIds);
  const selectAllId = useId();
  const showCompletedId = useId();

  // A view can have several headers (a project and its subprojects): each one
  // counts and toggles its own tasks and leaves the rest of the selection alone.
  const selectedHere = allTaskIds.filter((id) => selectedIds.has(id)).length;
  const Heading = headingLevel === 1 ? 'h1' : 'h2';

  const handleSelectAll = () => {
    const next = new Set(selectedIds);
    allTaskIds.forEach((id) => (allSelected ? next.delete(id) : next.add(id)));
    selectAll(Array.from(next));
  };

  return (
    <div className="mb-4">
      <Heading className="text-title font-bold text-ink">{title}</Heading>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-1">
        <span className="text-ui text-ink-subtle">
          {taskCount} {taskCount === 1 ? 'task' : 'tasks'}
        </span>
        {allTaskIds.length > 0 && (
          <div className="flex items-center gap-2 text-ui text-ink-subtle">
            <SquareCheckbox id={selectAllId} checked={allSelected} onCheckedChange={handleSelectAll} />
            <label htmlFor={selectAllId} className="cursor-pointer">
              {selectedHere > 0 ? `${selectedHere} selected` : 'Select all'}
            </label>
          </div>
        )}
        {onShowCompletedChange && (
          <div className="flex items-center gap-2 text-ui text-ink-subtle">
            <SquareCheckbox
              id={showCompletedId}
              checked={showCompleted}
              onCheckedChange={(checked) => onShowCompletedChange(checked === true)}
            />
            <label htmlFor={showCompletedId} className="cursor-pointer">
              Show completed
            </label>
          </div>
        )}
        {spaceFilter && <SpaceFilter />}
        {projectFilter && <ProjectFilter allSpaces={spaceFilter} />}
      </div>
    </div>
  );
}
