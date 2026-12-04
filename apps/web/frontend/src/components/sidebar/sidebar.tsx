'use client';

import { useId, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useProjects, useMoveProject, useDeleteProject } from '@/hooks/use-projects';
import { useStoredFlag } from '@/hooks/use-stored-flag';
import { useTasks } from '@/hooks/use-tasks';
import { ScrollArea } from '@/components/ui/scroll-area';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { NavItem } from './nav-item';
import { SearchBox } from './search-box';
import { ProjectFormModal } from './project-form-modal';
import { NewOrganizationDialog, SpaceIcon } from './space-dialogs';
import { SpaceSettingsDialog } from './space-settings-dialog';
import { organizationAnchor } from '@/lib/space';
import {
  Calendar,
  CalendarDays,
  CalendarOff,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  Hash,
  Inbox,
  LogOut,
  MoreHorizontal,
  Pencil,
  Plus,
  Settings,
  Trash2,
  TriangleAlert,
  Users,
} from 'lucide-react';
import { useAuth } from '@/hooks/use-auth';
import { useSpace } from '@/contexts/space-context';
import { buildProjectTree } from '@/lib/projects';
import { useProjectTreeDrag } from './use-project-tree-drag';
import { Project, Space, Task } from '@/types';
import { cn } from '@/lib/utils';

interface SidebarProps {
  currentView: string;
  onAddTask: () => void;
  /** Called when a navigation row is activated or a search is submitted (closes the mobile drawer). */
  onNavigate?: () => void;
}

/**
 * The sidebar: the lists that are not tied to one space, then one block per
 * space (the personal space, then every organization) with that space's
 * projects.
 */
export function Sidebar({ currentView, onAddTask, onNavigate }: SidebarProps) {
  const [showLogoutConfirm, setShowLogoutConfirm] = useState(false);
  const [creatingOrganization, setCreatingOrganization] = useState(false);
  const { logout, logoutEverywhere } = useAuth();
  const { spaces, personal, current, scope, spaceFilter } = useSpace();

  // No date and Overdue count what their views list: the spaces that pass the space filter.
  const listed = scope ?? personal.id;
  const countListed = (tasks: Task[]) =>
    spaceFilter.size === 0 ? tasks.length : tasks.filter((task) => spaceFilter.has(task.space_id)).length;
  const { data: inboxTasks = [] } = useTasks({ project_id: 'inbox', completed: 'false', space: personal.id });
  const { data: noDateTasks = [] } = useTasks({ has_due_date: 'false', completed: 'false', space: listed });
  const { data: overdueTasks = [] } = useTasks({ overdue: 'true', space: listed });

  // These rows open their view in the personal space (or across spaces): no space in the link.
  const navProps = (view: string) => ({
    view,
    active: currentView === view && current.id === personal.id,
    onNavigate,
  });

  return (
    <aside aria-label="Sidebar" className="w-[260px] bg-surface-warm border-r border-stone-200 flex flex-col">
      <div className="p-4 space-y-3">
        <button
          type="button"
          onClick={onAddTask}
          className="flex items-center gap-2 px-[10px] py-1 text-brand hover:bg-brand/10 rounded-[5px] transition-colors font-semibold text-body cursor-pointer"
        >
          <Plus aria-hidden="true" className="h-5 w-5" />
          Add task
        </button>

        <SearchBox onSubmit={onNavigate} />
      </div>

      <ScrollArea className="flex-1 min-h-0 px-2">
        <nav aria-label="Views" className="space-y-1">
          <NavItem icon={<Inbox />} label="Inbox" count={inboxTasks.length} {...navProps('inbox')} />
          <NavItem icon={<Calendar />} label="Today" {...navProps('today')} />
          <NavItem icon={<CalendarDays />} label="Upcoming" {...navProps('upcoming-projects')} />
          <NavItem icon={<CalendarOff />} label="No date" count={countListed(noDateTasks)} {...navProps('no-date')} />
          <NavItem icon={<TriangleAlert />} label="Overdue" count={countListed(overdueTasks)} {...navProps('overdue')} />
          <NavItem icon={<CircleCheck />} label="Completed" {...navProps('completed')} />
        </nav>

        {spaces.map((space) => (
          <SpaceBlock key={space.id} space={space} currentView={currentView} onNavigate={onNavigate} />
        ))}

        <button
          type="button"
          onClick={() => setCreatingOrganization(true)}
          className="mt-4 mb-2 flex w-full items-center gap-2 rounded-[5px] px-2 py-[5px] text-ui text-ink-subtle hover:bg-stone-200/50 hover:text-ink transition-colors cursor-pointer"
        >
          <Plus aria-hidden="true" className="h-4 w-4" />
          New organization
        </button>
      </ScrollArea>

      <div className="p-2 border-t border-stone-200">
        <NavItem
          icon={<Settings />}
          label="Settings"
          view="settings"
          active={currentView === 'settings'}
          onNavigate={onNavigate}
          className="text-ink-subtle"
        />
        <button
          type="button"
          onClick={() => setShowLogoutConfirm(true)}
          className="w-full flex items-center gap-2 px-2 py-[5px] rounded-[5px] text-ui text-ink-subtle hover:bg-stone-200/50 hover:text-ink transition-colors cursor-pointer"
        >
          <LogOut aria-hidden="true" className="h-4 w-4" />
          <span>Log out</span>
        </button>
      </div>

      <ConfirmDialog
        open={showLogoutConfirm}
        onOpenChange={setShowLogoutConfirm}
        title="Log out?"
        description={
          <>
            Are you sure you want to log out?{' '}
            <button
              type="button"
              onClick={logoutEverywhere}
              className="font-medium text-brand hover:underline cursor-pointer"
            >
              Log out on all devices
            </button>{' '}
            instead, if a device with your account was lost.
          </>
        }
        confirmLabel="Log out"
        cancelLabel="Cancel"
        onConfirm={logout}
      />

      <NewOrganizationDialog open={creatingOrganization} onOpenChange={setCreatingOrganization} />
    </aside>
  );
}

interface SpaceBlockProps {
  space: Space;
  currentView: string;
  onNavigate?: () => void;
}

/** localStorage: the ids of the spaces whose block is collapsed. */
const COLLAPSED_SPACES_KEY = 'theself.collapsedSpaces';

/**
 * One space in the sidebar: its name, which collapses the block, then its
 * projects (a two-level tree that is reordered by dragging). The heading has
 * the "add project" button; an organization also has its own Inbox row and a
 * members button.
 */
function SpaceBlock({ space, currentView, onNavigate }: SpaceBlockProps) {
  const router = useRouter();
  const { current } = useSpace();
  const isPersonal = space.kind === 'personal';
  // In links the personal space is the default and is left out.
  const linkSpace = isPersonal ? undefined : space.id;

  const [collapsed, setCollapsed] = useStoredFlag(COLLAPSED_SPACES_KEY, space.id);
  const contentId = useId();
  // `project` (edit) and `parent` (new subproject) are kept after closing so the dialog does not change while it animates out.
  const [projectForm, setProjectForm] = useState<{ open: boolean; project: Project | null; parent: Project | null }>({
    open: false,
    project: null,
    parent: null,
  });
  const [deletingProject, setDeletingProject] = useState<Project | null>(null);
  const [openDropdownId, setOpenDropdownId] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const { data: projects = [] } = useProjects(space.id);
  const moveProject = useMoveProject(space.id);
  const deleteProject = useDeleteProject(space.id);

  const projectTree = buildProjectTree(projects);
  const drag = useProjectTreeDrag({
    tree: projectTree,
    onMove: (move) => moveProject.mutate(move),
  });
  const deletingHasSubprojects = projects.some((p) => p.parent_id === deletingProject?.id);

  const navProps = (view: string) => ({
    view,
    space: linkSpace,
    active: currentView === view && current.id === space.id,
    onNavigate,
  });

  const renderProjectRow = (project: Project, canHaveSubprojects: boolean) => {
    const menuOpen = openDropdownId === project.id;
    const revealed = menuOpen
      ? 'opacity-100'
      : 'opacity-0 group-hover:opacity-100 group-has-[:focus-visible]:opacity-100';
    return (
      <NavItem
        icon={<Hash />}
        label={project.name}
        {...navProps(`project-${project.id}`)}
        trailing={
          <div className="relative z-10 flex shrink-0 items-center gap-0.5">
            {canHaveSubprojects && (
              <button
                type="button"
                onClick={() => setProjectForm({ open: true, project: null, parent: project })}
                aria-label={`Add subproject to ${project.name}`}
                title="Add subproject"
                className={cn(
                  'h-5 w-5 flex items-center justify-center rounded hover:bg-stone-300/50 text-ink-subtle hover:text-ink cursor-pointer',
                  revealed
                )}
              >
                <Plus aria-hidden="true" className="h-4 w-4" />
              </button>
            )}
            {/* The count gives way to the menu button on hover, on keyboard focus and while the menu is open. */}
            <div className="relative h-5 w-5 shrink-0 flex items-center justify-end">
              {project.task_count !== undefined && project.task_count > 0 && (
                <span
                  className={cn(
                    'text-caption text-ink-faint leading-none',
                    menuOpen ? 'hidden' : 'group-hover:hidden group-has-[:focus-visible]:hidden'
                  )}
                >
                  {project.task_count}
                </span>
              )}
              <DropdownMenu
                modal={false}
                open={menuOpen}
                onOpenChange={(open) => setOpenDropdownId(open ? project.id : null)}
              >
                <DropdownMenuTrigger asChild>
                  <button
                    type="button"
                    aria-label={`Actions for project ${project.name}`}
                    className={cn(
                      'absolute inset-0 flex items-center justify-end rounded hover:bg-stone-300/50 text-ink-subtle hover:text-ink cursor-pointer',
                      revealed
                    )}
                  >
                    <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" side="bottom" sideOffset={4}>
                  <DropdownMenuItem onClick={() => setProjectForm({ open: true, project, parent: null })}>
                    <Pencil className="h-4 w-4 mr-2" />
                    Edit
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setDeletingProject(project)} className="text-red-600">
                    <Trash2 className="h-4 w-4 mr-2" />
                    Delete
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </div>
        }
      />
    );
  };

  return (
    <section aria-label={space.name} className="mt-5">
      <div className="flex items-center gap-1 px-2 py-1">
        <button
          type="button"
          onClick={() => setCollapsed(!collapsed)}
          aria-expanded={!collapsed}
          aria-controls={contentId}
          className="flex min-w-0 flex-1 items-center gap-2 rounded-[3px] text-left text-ui font-semibold text-ink cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <SpaceIcon space={space} />
          <h2 className="min-w-0 truncate">{space.name}</h2>
          {collapsed ? (
            <ChevronRight aria-hidden="true" className="h-3 w-3 shrink-0 text-ink-subtle" />
          ) : (
            <ChevronDown aria-hidden="true" className="h-3 w-3 shrink-0 text-ink-subtle" />
          )}
        </button>
        <DropdownMenu modal={false}>
          <DropdownMenuTrigger asChild>
            <button type="button" aria-label={`More for ${space.name}`} title="More" className={headingButton}>
              <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            <DropdownMenuItem onClick={() => setSettingsOpen(true)}>
              <Settings className="h-4 w-4 mr-2" />
              Edit settings
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        {!isPersonal && (
          // The members of an organization are managed in Settings
          <Link
            href={`/?view=settings#${organizationAnchor(space.id)}`}
            onClick={onNavigate}
            aria-label={`Members of ${space.name}`}
            title="Members"
            className={headingButton}
          >
            <Users aria-hidden="true" className="h-4 w-4" />
          </Link>
        )}
        <button
          type="button"
          onClick={() => setProjectForm({ open: true, project: null, parent: null })}
          aria-label={`Add project to ${space.name}`}
          title="Add project"
          className={headingButton}
        >
          <Plus aria-hidden="true" className="h-4 w-4" />
        </button>
      </div>

      <div id={contentId} className={cn('space-y-0.5', collapsed && 'hidden')}>
        {/* Tasks of an organization that are in no project. The personal Inbox is at the top of the sidebar. */}
        {!isPersonal && <OrganizationInbox organization={space} {...navProps('inbox')} />}

        {projectTree.map(({ project, children }) => {
          const zone = drag.dropZone(project.id);
          return (
            // The lines are drawn around the whole group: a project dropped
            // after a top-level project lands below its subprojects.
            <div
              key={project.id}
              className={cn(
                'space-y-0.5',
                zone && zone !== 'inside' && 'border-brand',
                zone === 'before' && 'border-t-2',
                zone === 'after' && 'border-b-2'
              )}
            >
              <div
                {...drag.getRowProps(project)}
                className={cn(
                  'rounded-[5px] transition-all',
                  drag.draggedId === project.id && 'opacity-50',
                  // The dragged project becomes a subproject of this one.
                  zone === 'inside' && 'ring-2 ring-inset ring-brand'
                )}
              >
                {renderProjectRow(project, true)}
              </div>
              {children.map((child) => {
                const childZone = drag.dropZone(child.id);
                return (
                  <div
                    key={child.id}
                    {...drag.getRowProps(child)}
                    className={cn(
                      'ml-5 transition-all',
                      drag.draggedId === child.id && 'opacity-50',
                      childZone && 'border-brand',
                      childZone === 'before' && 'border-t-2',
                      childZone === 'after' && 'border-b-2'
                    )}
                  >
                    {renderProjectRow(child, false)}
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>

      <SpaceSettingsDialog space={space} open={settingsOpen} onClose={() => setSettingsOpen(false)} />

      <ProjectFormModal
        open={projectForm.open}
        project={projectForm.project}
        parent={projectForm.parent}
        spaceId={space.id}
        onClose={() => setProjectForm((prev) => ({ ...prev, open: false }))}
      />


      <ConfirmDialog
        open={deletingProject !== null}
        onOpenChange={(open) => !open && setDeletingProject(null)}
        title="Delete project?"
        description={
          <>
            The <strong>{deletingProject?.name}</strong> project and all of its tasks will be permanently deleted.
            {deletingHasSubprojects && ' Its subprojects are kept and become top-level projects.'}
          </>
        }
        confirmLabel="Delete"
        cancelLabel="Cancel"
        onConfirm={() => {
          if (deletingProject) {
            deleteProject.mutate(deletingProject.id, {
              onSuccess: () => {
                setDeletingProject(null);
                if (currentView === `project-${deletingProject.id}`) {
                  router.push(linkSpace ? `/?view=inbox&space=${encodeURIComponent(linkSpace)}` : '/?view=inbox');
                }
              },
            });
          }
        }}
        variant="destructive"
      />
    </section>
  );
}

/** Controls at the right of a space heading. Always visible: a new person must see where projects are added and the space is set up. */
const headingButton =
  'shrink-0 p-1 rounded text-ink-muted hover:bg-surface-active hover:text-ink cursor-pointer';

type RowNavProps = { view: string; space?: string; active: boolean; onNavigate?: () => void };

function OrganizationInbox({ organization, ...navProps }: { organization: Space } & RowNavProps) {
  const { data: tasks = [] } = useTasks({ project_id: 'inbox', completed: 'false', space: organization.id });
  return <NavItem icon={<Inbox />} label="Inbox" count={tasks.length} {...navProps} />;
}
