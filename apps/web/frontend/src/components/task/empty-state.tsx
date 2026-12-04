/** Centered placeholder shown when a list has nothing to display. */
export function EmptyState({ message }: { message: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-12 text-muted-foreground">
      <p>{message}</p>
    </div>
  );
}
