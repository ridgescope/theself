'use client';

import { ComponentProps } from 'react';
import { Checkbox } from '@/components/ui/checkbox';
import { cn } from '@/lib/utils';

/**
 * The square option checkbox (bulk selection, "Show completed", label picker),
 * as opposed to the round one that completes a task.
 */
export function SquareCheckbox({ className, ...props }: ComponentProps<typeof Checkbox>) {
  return (
    <Checkbox
      className={cn(
        'cursor-pointer border-gray-300 bg-white shadow-none',
        'data-[state=checked]:border-blue-500 data-[state=checked]:bg-blue-500 data-[state=checked]:text-white',
        className
      )}
      {...props}
    />
  );
}
