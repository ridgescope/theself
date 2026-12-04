'use client';

import { ReactNode, useState } from 'react';
import { Building2, Hash, Inbox, Layers, ListFilter, Search, User, X } from 'lucide-react';
import { SquareCheckbox } from '@/components/task';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { INBOX_FILTER_KEY, useProjectFilter } from '@/contexts/project-filter-context';
import { useSpace } from '@/contexts/space-context';
import { useProjects } from '@/hooks/use-projects';
import { orderProjects } from '@/lib/projects';
import { cn } from '@/lib/utils';

interface FilterOption {
  key: string;
  name: string;
  Icon: typeof Hash;
  /** A subproject: shown indented under its parent. */
  nested?: boolean;
}

/**
 * Popover body: a name search, the matching options and "Show all projects".
 * It is mounted only while the popover is open, so the search starts empty every time.
 */
function ProjectFilterOptions({ options }: { options: FilterOption[] }) {
  const { selectedKeys, toggle, clear } = useProjectFilter();
  const [search, setSearch] = useState('');

  const needle = search.trim().toLowerCase();
  const matches = needle ? options.filter((option) => option.name.toLowerCase().includes(needle)) : options;

  return (
    <>
      <div className="flex items-center gap-2 border-b px-3 py-2">
        <Search aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-ink-faint" />
        <input
          autoFocus
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          onKeyDown={(e) => {
            // Enter ticks the first match, so a project can be chosen without leaving the keyboard.
            if (e.key === 'Enter' && needle && matches.length > 0) {
              e.preventDefault();
              toggle(matches[0].key);
            }
          }}
          placeholder="Find a project"
          aria-label="Find a project"
          className="min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-faint"
        />
      </div>
      <ul className="max-h-[min(20rem,var(--radix-popover-content-available-height))] overflow-y-auto p-1">
        {matches.map(({ key, name, Icon, nested }) => (
          // Search results are a flat list of matches, so they are not indented.
          <li key={key} className={cn(nested && !needle && 'pl-5')}>
            <label className="flex items-center gap-2 rounded px-2 py-1.5 text-ui text-ink hover:bg-surface-hover cursor-pointer">
              <SquareCheckbox checked={selectedKeys.has(key)} onCheckedChange={() => toggle(key)} />
              <Icon aria-hidden="true" className="h-4 w-4 shrink-0 text-ink-subtle" />
              <span className="truncate">{name}</span>
            </label>
          </li>
        ))}
        {matches.length === 0 && <li className="px-2 py-1.5 text-ui text-ink-subtle">No projects found</li>}
      </ul>
      {selectedKeys.size > 0 && (
        <div className="border-t p-1">
          <button
            type="button"
            onClick={clear}
            className="block w-full rounded px-2 py-1.5 text-left text-ui text-ink-muted hover:bg-surface-hover cursor-pointer"
          >
            Show all projects
          </button>
        </div>
      )}
    </>
  );
}

interface FilterControlProps {
  /** What the control says: the "everything" label, or the chosen options. */
  label: string;
  /** Something is filtered out. */
  isActive: boolean;
  /** "project" or "space", for the accessible names. */
  noun: string;
  /** The "everything" label, e.g. "All projects". */
  allLabel: string;
  Icon: typeof Hash;
  onClear: () => void;
  /** The popover body. */
  children: ReactNode;
}

/** A header filter: a button that opens the options, and a cross that clears the filter while it is set. */
function FilterControl({ label, isActive, noun, allLabel, Icon, onClear, children }: FilterControlProps) {
  return (
    <div className="flex min-w-0 items-center gap-1 text-ui">
      <Popover>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={isActive ? `Filter by ${noun}: ${label}` : `Filter by ${noun}`}
            className={cn(
              'flex min-w-0 items-center gap-1.5 rounded-[3px] cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-ring',
              isActive ? 'font-medium text-brand' : 'text-ink-subtle hover:text-ink'
            )}
          >
            <Icon aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{label}</span>
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-60 p-0">
          {children}
        </PopoverContent>
      </Popover>
      {isActive && (
        <button
          type="button"
          onClick={onClear}
          aria-label={`Clear ${noun} filter`}
          title={`Show ${allLabel.toLowerCase()}`}
          className="flex shrink-0 items-center rounded-[3px] text-ink-subtle hover:text-ink cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <X aria-hidden="true" className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

/**
 * Header control of the lists that span spaces: limits them to the chosen
 * spaces (any number of them, or none for all). Hidden while the user has one space.
 */
export function SpaceFilter() {
  const { spaces, spaceFilter, toggleSpaceFilter, clearSpaceFilter } = useSpace();
  if (spaces.length < 2) return null;

  const chosen = spaces.filter((space) => spaceFilter.has(space.id));
  const isActive = chosen.length > 0;
  const label = !isActive ? 'All spaces' : chosen.length === 1 ? chosen[0].name : `${chosen.length} spaces`;

  return (
    <FilterControl
      label={label}
      isActive={isActive}
      noun="space"
      allLabel="All spaces"
      Icon={Layers}
      onClear={clearSpaceFilter}
    >
      <ul className="max-h-[min(20rem,var(--radix-popover-content-available-height))] overflow-y-auto p-1">
        {spaces.map((space) => {
          const Icon = space.kind === 'personal' ? User : Building2;
          return (
            <li key={space.id}>
              <label className="flex items-center gap-2 rounded px-2 py-1.5 text-ui text-ink hover:bg-surface-hover cursor-pointer">
                <SquareCheckbox
                  checked={spaceFilter.has(space.id)}
                  onCheckedChange={() => toggleSpaceFilter(space.id)}
                />
                <Icon aria-hidden="true" className="h-4 w-4 shrink-0 text-ink-subtle" />
                <span className="truncate">{space.name}</span>
              </label>
            </li>
          );
        })}
      </ul>
      {isActive && (
        <div className="border-t p-1">
          <button
            type="button"
            onClick={clearSpaceFilter}
            className="block w-full rounded px-2 py-1.5 text-left text-ui text-ink-muted hover:bg-surface-hover cursor-pointer"
          >
            Show all spaces
          </button>
        </div>
      )}
    </FilterControl>
  );
}

/**
 * Header control that limits a list to the chosen projects (any number of them, or none for all).
 * With `allSpaces` (a list that spans spaces) it offers the projects of the spaces the space filter lets through.
 */
export function ProjectFilter({ allSpaces = false }: { allSpaces?: boolean }) {
  const { scope, spaces, current, spaceFilter } = useSpace();
  const { data: loaded = [] } = useProjects(allSpaces ? scope : undefined);
  const projects =
    allSpaces && spaceFilter.size > 0 ? loaded.filter((project) => spaceFilter.has(project.space_id)) : loaded;
  // Projects of two spaces may share a name: say which space each is from, unless only the current one is listed.
  const named = allSpaces && new Set(projects.map((project) => project.space_id)).size > 1;
  const spaceName = (spaceId: string) =>
    named || spaceId !== current.id ? `${spaces.find((space) => space.id === spaceId)?.name ?? ''} · ` : '';
  const { selectedKeys, clear } = useProjectFilter();

  const options: FilterOption[] = [
    { key: INBOX_FILTER_KEY, name: 'Inbox', Icon: Inbox },
    // Each space's projects together, the spaces in the order they are listed everywhere else
    ...spaces.flatMap((space) => orderProjects(projects.filter((project) => project.space_id === space.id))).map((project) => ({
      key: project.id,
      name: spaceName(project.space_id) + project.name,
      Icon: Hash,
      nested: project.parent_id !== null,
    })),
  ];
  const chosen = options.filter((option) => selectedKeys.has(option.key));
  const isActive = chosen.length > 0;
  const label = !isActive ? 'All projects' : chosen.length === 1 ? chosen[0].name : `${chosen.length} projects`;

  return (
    <FilterControl
      label={label}
      isActive={isActive}
      noun="project"
      allLabel="All projects"
      Icon={ListFilter}
      onClear={clear}
    >
      <ProjectFilterOptions options={options} />
    </FilterControl>
  );
}
