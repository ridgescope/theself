'use client';

import { useEffect } from 'react';
import { useSpace } from '@/contexts/space-context';
import { Account } from './settings/account';
import { Agents } from './settings/agents';
import { Organization } from './settings/organizations';

/** The Settings page: the account, the agents' accesses, and each organization's members (`views/settings/`). */
export function SettingsView() {
  const { spaces } = useSpace();
  const organizations = spaces.filter((space) => space.kind === 'organization');

  // A link from the sidebar names an organization: bring its block into view
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id) document.getElementById(id)?.scrollIntoView();
  }, []);

  return (
    <div>
      <h1 className="mb-6 text-title font-bold text-ink">Settings</h1>
      <Account />
      <Agents />
      {organizations.length > 0 && (
        <h2 className="mb-4 text-caption font-semibold uppercase tracking-wide text-ink-subtle">Organizations</h2>
      )}
      {organizations.map((space) => (
        <Organization key={space.id} space={space} />
      ))}
    </div>
  );
}
