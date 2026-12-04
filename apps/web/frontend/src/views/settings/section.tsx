/** A select of the Settings page: a role, a space, an agent's rights. */
export const selectClass =
  'h-[32px] w-[140px] shrink-0 rounded-[5px] border border-hairline-strong bg-white px-2 text-ui text-ink focus:border-ink-subtle focus:outline-none cursor-pointer disabled:cursor-not-allowed disabled:opacity-60';

/** A titled block of the Settings page. */
export function Section({
  id,
  title,
  description,
  children,
}: {
  id?: string;
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <section id={id} className="mb-10 scroll-mt-6">
      <h2 className="text-[16px] font-semibold text-ink">{title}</h2>
      {description && <p className="mt-1 text-ui text-ink-muted">{description}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}
