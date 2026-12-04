import { useState } from 'react';

type DropPosition = 'before' | 'after';

interface UseDragReorderOptions {
  /** Current order of the reorderable items. */
  ids: string[];
  /** Called with the new order; omit to disable dragging. */
  onReorder?: (ids: string[]) => void;
  /** Extra `dataTransfer` entries set on drag start, e.g. a source tag for other drop targets. */
  dragData?: Record<string, string>;
}

/**
 * HTML5 drag-and-drop reordering of a flat list. Spread `getItemProps(id)` on
 * each item's element and draw the drop indicator from `dropPosition(id)`:
 * the dragged item is inserted before or after the hovered item depending on
 * which half the pointer is in, so the indicator edge is where it lands.
 * Drags that did not start on one of these items are ignored and left to
 * bubble, so a parent can still accept external drops.
 */
export function useDragReorder({ ids, onReorder, dragData }: UseDragReorderOptions) {
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [over, setOver] = useState<{ id: string; position: DropPosition } | null>(null);

  const reset = () => {
    setDraggedId(null);
    setOver(null);
  };

  const pointerPosition = (e: React.DragEvent): DropPosition => {
    const rect = e.currentTarget.getBoundingClientRect();
    return e.clientY < rect.top + rect.height / 2 ? 'before' : 'after';
  };

  const reorder = (targetId: string, position: DropPosition) => {
    if (!draggedId || draggedId === targetId || !onReorder) return;
    const next = ids.filter((id) => id !== draggedId);
    const targetIndex = next.indexOf(targetId);
    if (targetIndex === -1 || next.length === ids.length) return;
    next.splice(targetIndex + (position === 'after' ? 1 : 0), 0, draggedId);
    if (next.some((id, index) => id !== ids[index])) {
      onReorder(next);
    }
  };

  const getItemProps = (id: string) => ({
    draggable: !!onReorder,
    onDragStart: (e: React.DragEvent) => {
      setDraggedId(id);
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', id);
      Object.entries(dragData ?? {}).forEach(([type, value]) => e.dataTransfer.setData(type, value));
    },
    onDragOver: (e: React.DragEvent) => {
      if (!draggedId) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      const position = pointerPosition(e);
      setOver((prev) => (prev?.id === id && prev.position === position ? prev : { id, position }));
    },
    onDragLeave: (e: React.DragEvent) => {
      // dragleave also fires when moving onto a child element; ignore those.
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
        setOver(null);
      }
    },
    onDrop: (e: React.DragEvent) => {
      if (!draggedId) return;
      e.preventDefault();
      reorder(id, pointerPosition(e));
      reset();
    },
    // Fires on the source element however the drag ends, including a cancelled one.
    onDragEnd: reset,
  });

  /** Where the dragged item would land relative to item `id`, or null when it is not a drop target. */
  const dropPosition = (id: string): DropPosition | null =>
    over?.id === id && draggedId !== null && draggedId !== id ? over.position : null;

  return {
    draggedId,
    getItemProps,
    dropPosition,
  };
}
