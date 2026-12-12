import type { ReactNode } from 'react';

export type BadgeTone = 'neutral' | 'brand' | 'success' | 'warning' | 'danger';

interface BadgeProps {
  tone?: BadgeTone;
  pulse?: boolean;
  children: ReactNode;
  testId?: string;
}

export function Badge({
  tone = 'neutral',
  pulse = false,
  children,
  testId,
}: BadgeProps) {
  return (
    <span className={`badge badge-${tone}`} data-testid={testId}>
      {pulse ? (
        <span
          className="pulse-dot pulse-dot-active"
          aria-hidden="true"
        />
      ) : null}
      {children}
    </span>
  );
}
