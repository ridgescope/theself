'use client';

import { Fragment, ReactNode } from 'react';
import { Hash, Inbox } from 'lucide-react';
import { useSpace } from '@/contexts/space-context';
import { useProjects } from '@/hooks/use-projects';
import { orderProjects } from '@/lib/projects';
import { ALL_SPACES } from '@/lib/space';
import { cn } from '@/lib/utils';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

interface ProjectPickerProps {
  /** Receives the chosen project id (null for Inbox) and the space it is in. */
  onChange: (projectId: string | null, spaceId: string) => void;
  /** List the projects of this one space instead of the current one. Ignored with `allSpaces`. */
  space?: string;
  /**
   * List every space of the user, each under its name with its own Inbox and
   * projects, as in the sidebar: for a new task, where it goes; for an
   * existing one, a project of another space moves the task there
   * (`useTransferTask`).
   */
  allSpaces?: boolean;
  /** The trigger element (rendered through `asChild`). */
  children: ReactNode;
  contentClassName?: string;
}

/** Dropdown listing Inbox followed by every project; subprojects are indented under their parent. */
export function ProjectPicker({ onChange, space, allSpaces = false, children, contentClassName }: ProjectPickerProps) {
  const { spaces, current } = useSpace();
  // With one space there is nothing to group
  const grouped = allSpaces && spaces.length > 1;
  const { data: projects = [] } = useProjects(grouped ? ALL_SPACES : space);

  const groups = grouped
    ? spaces.map((s) => ({ id: s.id, name: s.name, projects: projects.filter((p) => p.space_id === s.id) }))
    : [{ id: space ?? current.id, name: null, projects }];

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      <DropdownMenuContent
        align="start"
        className={cn('max-h-[min(24rem,var(--radix-dropdown-menu-content-available-height))] overflow-y-auto', contentClassName)}
      >
        {groups.map((group, index) => (
          <Fragment key={group.id}>
            {index > 0 && <DropdownMenuSeparator />}
            {group.name && (
              <DropdownMenuLabel className="text-caption font-semibold text-ink-muted">{group.name}</DropdownMenuLabel>
            )}
            <DropdownMenuItem onClick={() => onChange(null, group.id)}>
              <Inbox className="h-4 w-4 mr-2" />
              Inbox
            </DropdownMenuItem>
            {orderProjects(group.projects).map((project) => (
              <DropdownMenuItem
                key={project.id}
                onClick={() => onChange(project.id, group.id)}
                className={cn(project.parent_id && 'pl-7')}
              >
                <Hash className="h-4 w-4 mr-2" />
                {project.name}
              </DropdownMenuItem>
            ))}
          </Fragment>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
