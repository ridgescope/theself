/**
 * Everything about tasks as server state, by concern (`hooks/tasks/`):
 * the queries, the optimistic cache helpers they share, edits and deletes,
 * completion with its undo, moves between projects and spaces, and positions.
 */
export { invalidateTaskData, spaceOfTask } from './tasks/cache';
export * from './tasks/queries';
export * from './tasks/mutations';
export * from './tasks/completion';
export * from './tasks/move';
export * from './tasks/positions';
