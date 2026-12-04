'use client';

import { useId, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { useAuth } from '@/hooks/use-auth';
import { browserTimeZone } from '@/lib/dates';
import { Section } from './section';
import { Button } from '@/components/ui/button';

/** Every IANA time zone this browser knows, with the person's own first if it is missing. */
function timeZoneNames(current: string | null): string[] {
  const known = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : [];
  const names = known.includes('UTC') ? known : ['UTC', ...known];
  return current && !names.includes(current) ? [current, ...names] : names;
}

/** The time zone of the person's days: which day "today" is, what is overdue. Saved when chosen. */
function TimeZoneField() {
  const { user, changeTimeZone } = useAuth();
  const queryClient = useQueryClient();
  const [saving, setSaving] = useState(false);
  const fieldId = useId();
  const names = useMemo(() => timeZoneNames(user?.timezone ?? null), [user?.timezone]);
  if (!user) return null;
  const browser = browserTimeZone();

  const choose = (zone: string) => {
    setSaving(true);
    changeTimeZone(zone)
      // overdue and today's lists are counted in the new zone
      .then(() => queryClient.invalidateQueries({ queryKey: ['tasks'] }))
      .catch((failure: unknown) =>
        toast.error("Couldn't change the time zone", { description: failure instanceof Error ? failure.message : undefined })
      )
      .finally(() => setSaving(false));
  };

  return (
    <div className="mt-4">
      <label htmlFor={fieldId} className="block text-ui font-medium text-ink">
        Time zone
      </label>
      <p className="mb-1.5 mt-0.5 text-caption text-ink-subtle">
        Decides which day is today and what is overdue, here and for your agents.
      </p>
      <div className="flex items-center gap-2">
        <select
          id={fieldId}
          value={user.timezone ?? ''}
          disabled={saving}
          onChange={(e) => choose(e.target.value)}
          className="h-[32px] max-w-full rounded-[5px] border border-hairline-strong bg-white px-2 text-body text-ink focus:border-ink-subtle focus:outline-none"
        >
          {!user.timezone && <option value="">Not set</option>}
          {names.map((name) => (
            <option key={name} value={name}>
              {name.replace(/_/g, ' ')}
            </option>
          ))}
        </select>
        {user.timezone !== browser && (
          <button
            type="button"
            disabled={saving}
            onClick={() => choose(browser)}
            className="text-ui text-ink-muted underline-offset-2 hover:underline cursor-pointer"
          >
            Use this device&apos;s ({browser.replace(/_/g, ' ')})
          </button>
        )}
      </div>
    </div>
  );
}

/** The signed-in person, the time zone of their days, and ending every session of the account. */
export function Account() {
  const { user, logoutEverywhere } = useAuth();
  const [confirming, setConfirming] = useState(false);
  if (!user) return null;

  return (
    <Section title="Account">
      <div className="text-body text-ink">{user.name || user.email}</div>
      {user.name && <div className="text-ui text-ink-subtle">{user.email}</div>}
      <TimeZoneField />
      <Button type="button" variant="subtle" size="compact" onClick={() => setConfirming(true)} className="mt-3">
        Log out on all devices
      </Button>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Log out on all devices?"
        description="Every session of your account ends, this one included: you will be asked to sign in again everywhere."
        confirmLabel="Log out everywhere"
        cancelLabel="Cancel"
        onConfirm={logoutEverywhere}
      />
    </Section>
  );
}
