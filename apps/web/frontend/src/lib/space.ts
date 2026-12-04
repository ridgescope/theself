/**
 * Which space API calls work on.
 *
 * The current space is the space of the view on screen (see `SpaceProvider`).
 * It is kept here as module state for one purpose: `fetchApi` sends it with a
 * request that does not name a space, which is how writes made from the
 * current view reach the right space. Reads name their space explicitly and
 * carry it in their query key.
 */

/** Scope of a listing that spans every space of the user (`GET /tasks`, `/projects`, ...). */
export const ALL_SPACES = 'all';

let currentSpaceId: string | undefined;

export function getCurrentSpaceId(): string | undefined {
  return currentSpaceId;
}

export function setCurrentSpaceId(id: string): void {
  currentSpaceId = id;
}

/** Id of an organization's block on the Settings page, for links to it. */
export function organizationAnchor(spaceId: string): string {
  return `organization-${spaceId}`;
}
