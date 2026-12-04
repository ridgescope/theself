'use client';

import { useState, Suspense, useEffect, useRef, useCallback } from 'react';
import { useSearchParams, useRouter } from 'next/navigation';
import { Menu } from 'lucide-react';
import { useAuth } from '@/hooks/use-auth';
import { Task } from '@/types';
import { useProjects } from '@/hooks/use-projects';
import { useLabels } from '@/hooks/use-labels';
import { useDayWatcher } from '@/hooks/use-today';
import { Sidebar } from '@/components/sidebar';
import { AddTaskModal } from '@/components/quick-add';
import { TaskDetailModal } from '@/components/task-detail';
import { TaskSelectionProvider } from '@/contexts/task-selection-context';
import { ProjectFilterProvider } from '@/contexts/project-filter-context';
import { SpaceProvider, useSpace } from '@/contexts/space-context';
import { SelectionToolbar } from '@/components/task';
import { cn } from '@/lib/utils';
import { TASK_PARAM } from '@/lib/task-link';
import {
  InboxView,
  TodayView,
  UpcomingView,
  NoDateView,
  OverdueView,
  CompletedView,
  ProjectView,
  LabelView,
  SearchView,
  SettingsView,
} from '@/views';

const SIDEBAR_ID = 'app-sidebar';

export default function Home() {
  return (
    <Suspense fallback={<div className="flex h-dvh bg-white items-center justify-center">Loading...</div>}>
      <AuthGate />
    </Suspense>
  );
}

/** Nothing below it renders (or fetches) before the user is known to be signed in. */
function AuthGate() {
  const { isLoading: isAuthLoading, isAuthenticated, error: authError, retry } = useAuth();
  const router = useRouter();

  useEffect(() => {
    // Only a session that is known to be absent leads to the login page
    if (!isAuthLoading && !authError && !isAuthenticated) {
      router.push('/login');
    }
  }, [isAuthLoading, authError, isAuthenticated, router]);

  if (isAuthLoading) {
    return <div className="min-h-dvh flex items-center justify-center">Loading...</div>;
  }
  if (authError) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-2 text-muted-foreground">
        <p>Couldn&apos;t load the app</p>
        <p className="text-ui">{authError}</p>
        <button type="button" onClick={retry} className="text-ui font-medium text-brand hover:underline cursor-pointer">
          Try again
        </button>
      </div>
    );
  }
  if (!isAuthenticated) {
    return null;
  }

  return (
    <SpaceProvider>
      <HomeContent />
    </SpaceProvider>
  );
}

function HomeContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const { current: currentSpace } = useSpace();

  const [showAddTaskModal, setShowAddTaskModal] = useState(false);
  // The open card is part of the address (`&task=<id>`), so the address of a task can be copied and
  // opened. Only the id is there: the modal reads the live task from the query cache.
  const selectedTaskId = searchParams.get(TASK_PARAM);
  // Replaces the entry: opening and closing cards leaves no trail for the Back button to walk through.
  const showTask = useCallback(
    (taskId: string | null) => {
      const params = new URLSearchParams(window.location.search);
      if (taskId) params.set(TASK_PARAM, taskId);
      else params.delete(TASK_PARAM);
      const search = params.toString();
      router.replace(search ? `/?${search}` : '/', { scroll: false });
    },
    [router]
  );
  // Below the md breakpoint the sidebar is an overlay drawer; this is ignored from md up.
  const [drawerOpen, setDrawerOpen] = useState(false);
  const sidebarRef = useRef<HTMLDivElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);

  const { data: projects = [] } = useProjects();
  const { data: labels = [] } = useLabels();
  useDayWatcher();

  // A search keeps the `view` param, so leaving the search returns to that view.
  const urlView = searchParams.get('view') || 'inbox';
  const urlSearch = searchParams.get('q') || '';
  const currentView = urlSearch ? 'search' : urlView;

  const handleTaskClick = (task: Task) => {
    showTask(task.id);
  };

  // While the drawer is open: focus it, and close it on Escape.
  useEffect(() => {
    if (!drawerOpen) return;
    const sidebar = sidebarRef.current;
    const menuButton = menuButtonRef.current;
    sidebar?.focus();
    const handleKeyDown = (e: KeyboardEvent) => {
      // A menu or dialog opened from the drawer handles its own Escape first.
      if (e.key === 'Escape' && !e.defaultPrevented) {
        setDrawerOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      // Hand focus back unless it has already moved on (e.g. into the add-task dialog).
      if (sidebar?.contains(document.activeElement)) {
        menuButton?.focus();
      }
    };
  }, [drawerOpen]);

  const viewProps = { projects, labels, onTaskClick: handleTaskClick };
  const closeDrawer = () => setDrawerOpen(false);

  function renderView() {
    if (currentView === 'search') {
      return <SearchView {...viewProps} query={urlSearch} />;
    }
    if (currentView === 'settings') return <SettingsView />;
    if (currentView === 'inbox') return <InboxView {...viewProps} />;
    if (currentView === 'today') return <TodayView {...viewProps} />;
    if (currentView === 'upcoming-projects') return <UpcomingView {...viewProps} />;
    if (currentView === 'no-date') return <NoDateView {...viewProps} />;
    if (currentView === 'overdue') return <OverdueView {...viewProps} />;
    if (currentView === 'completed') return <CompletedView {...viewProps} />;
    if (currentView.startsWith('project-')) {
      return <ProjectView {...viewProps} projectId={currentView.replace('project-', '')} />;
    }
    if (currentView.startsWith('label-')) {
      return <LabelView {...viewProps} labelId={currentView.replace('label-', '')} />;
    }
    return <InboxView {...viewProps} />;
  }

  return (
    // Nothing here is keyed by the space: a key would remount the sidebar (and reset
    // its scroll position) every time a project of another space is opened.
    <ProjectFilterProvider>
    {/* The same view in another space is another view: the selection does not carry over. */}
    <TaskSelectionProvider currentView={`${currentSpace.id}:${currentView}`}>
      <div className="flex h-dvh flex-col bg-[#f2f3f5] md:p-[18px]">
        <div className="mx-auto flex min-h-0 w-full max-w-[1770px] flex-1 overflow-hidden bg-white md:rounded-xl md:shadow-[0_10px_30px_rgba(0,0,0,0.08),_0_1px_0_rgba(0,0,0,0.04)]">
          {/* Drawer backdrop (below md only) */}
          {drawerOpen && (
            <div
              aria-hidden="true"
              className="fixed inset-0 z-30 bg-black/40 md:hidden"
              onClick={closeDrawer}
            />
          )}

          {/* In the layout from md up; an overlay drawer below it. */}
          <div
            id={SIDEBAR_ID}
            ref={sidebarRef}
            tabIndex={-1}
            className={cn(
              'flex shrink-0 outline-none',
              'max-md:fixed max-md:inset-y-0 max-md:left-0 max-md:z-40 max-md:max-w-[85vw] max-md:shadow-xl',
              'max-md:transition-[translate,visibility] max-md:duration-200',
              // `invisible` also takes the closed drawer out of the tab order.
              drawerOpen ? 'max-md:translate-x-0' : 'max-md:invisible max-md:-translate-x-full'
            )}
          >
            <Sidebar
              currentView={currentView}
              onAddTask={() => {
                closeDrawer();
                setShowAddTaskModal(true);
              }}
              onNavigate={closeDrawer}
            />
          </div>

          <main className="flex-1 min-w-0 flex flex-col overflow-hidden">
            <div className="flex h-12 shrink-0 items-center border-b border-hairline px-2 md:hidden">
              <button
                ref={menuButtonRef}
                type="button"
                onClick={() => setDrawerOpen(true)}
                aria-label="Open menu"
                aria-expanded={drawerOpen}
                aria-controls={SIDEBAR_ID}
                className="flex h-9 w-9 items-center justify-center rounded-[5px] text-ink-muted hover:bg-surface-hover cursor-pointer"
              >
                <Menu aria-hidden="true" className="h-5 w-5" />
              </button>
            </div>
            <div className="flex-1 overflow-auto">
              <div className="max-w-[800px] mx-auto px-4 pt-4 pb-[60px] md:px-9 md:pt-7">
                {renderView()}
              </div>
            </div>
          </main>
        </div>

        <SelectionToolbar />

        <TaskDetailModal
          taskId={selectedTaskId}
          onClose={() => showTask(null)}
        />

        <AddTaskModal
          open={showAddTaskModal}
          onClose={() => setShowAddTaskModal(false)}
        />
      </div>
    </TaskSelectionProvider>
    </ProjectFilterProvider>
  );
}
