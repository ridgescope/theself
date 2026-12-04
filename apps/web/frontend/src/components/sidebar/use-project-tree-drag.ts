import { useState } from 'react';
import { ProjectNode } from '@/lib/projects';
import { Project } from '@/types';

/** Where the dragged project lands relative to the hovered row. */
export type ProjectDropZone = 'before' | 'after' | 'inside';

interface UseProjectTreeDragOptions {
  tree: ProjectNode[];
  /** Called with the new parent (null: top level) and the index among the new siblings. */
  onMove: (move: { id: string; parentId: string | null; index: number }) => void;
}

/**
 * HTML5 drag-and-drop for the two-level project list. Spread `getRowProps`
 * on each project row and draw the indicator from `dropZone(id)`.
 *
 * A top-level row takes three kinds of drop: its top quarter puts the dragged
 * project before it, its bottom quarter after it (and after its subprojects),
 * and the middle makes the dragged project its last subproject. A subproject
 * row takes before/after, among the subprojects of the same parent. A project
 * that has subprojects stays top-level: it can only be dropped before or
 * after a top-level row.
 */
export function useProjectTreeDrag({ tree, onMove }: UseProjectTreeDragOptions) {
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [over, setOver] = useState<{ id: string; zone: ProjectDropZone } | null>(null);

  const reset = () => {
    setDraggedId(null);
    setOver(null);
  };

  const roots = tree.map((node) => node.project);
  const childrenOf = (id: string) => tree.find((node) => node.project.id === id)?.children ?? [];

  const zoneFor = (e: React.DragEvent, target: Project): ProjectDropZone | null => {
    if (!draggedId || draggedId === target.id) return null;
    const draggedHasChildren = childrenOf(draggedId).length > 0;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = (e.clientY - rect.top) / rect.height;

    if (target.parent_id) {
      if (draggedHasChildren) return null;
      return ratio < 0.5 ? 'before' : 'after';
    }
    if (draggedHasChildren) return ratio < 0.5 ? 'before' : 'after';
    if (ratio < 0.25) return 'before';
    if (ratio > 0.75) return 'after';
    return 'inside';
  };

  const drop = (target: Project, zone: ProjectDropZone) => {
    if (!draggedId) return;
    const dragged = [...roots, ...tree.flatMap((node) => node.children)].find((p) => p.id === draggedId);
    if (!dragged) return;

    const parentId = zone === 'inside' ? target.id : target.parent_id ?? null;
    const group = parentId ? childrenOf(parentId) : roots;
    const siblings = group.filter((p) => p.id !== draggedId);
    const index =
      zone === 'inside'
        ? siblings.length
        : siblings.findIndex((p) => p.id === target.id) + (zone === 'after' ? 1 : 0);

    const unchanged = (dragged.parent_id ?? null) === parentId && group.findIndex((p) => p.id === draggedId) === index;
    if (!unchanged) {
      onMove({ id: draggedId, parentId, index });
    }
  };

  const getRowProps = (project: Project) => ({
    draggable: true,
    onDragStart: (e: React.DragEvent) => {
      setDraggedId(project.id);
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', project.id);
    },
    onDragOver: (e: React.DragEvent) => {
      const zone = zoneFor(e, project);
      if (!zone) {
        setOver(null);
        return;
      }
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      setOver((prev) => (prev?.id === project.id && prev.zone === zone ? prev : { id: project.id, zone }));
    },
    onDragLeave: (e: React.DragEvent) => {
      // dragleave also fires when moving onto a child element; ignore those.
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
        setOver((prev) => (prev?.id === project.id ? null : prev));
      }
    },
    onDrop: (e: React.DragEvent) => {
      const zone = zoneFor(e, project);
      if (!zone) return;
      e.preventDefault();
      drop(project, zone);
      reset();
    },
    // Fires on the source element however the drag ends, including a cancelled one.
    onDragEnd: reset,
  });

  /** Where the dragged project would land relative to project `id`, or null when it is not the drop target. */
  const dropZone = (id: string): ProjectDropZone | null => (over?.id === id && draggedId !== null ? over.zone : null);

  return { draggedId, getRowProps, dropZone };
}
