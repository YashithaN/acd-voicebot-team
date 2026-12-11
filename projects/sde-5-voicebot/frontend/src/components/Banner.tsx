import type { ReactNode } from 'react';

export type BannerTone = 'info' | 'warning' | 'error';

interface BannerProps {
  tone: BannerTone;
  title: string;
  description?: string;
  role?: 'status' | 'alert';
  actions?: ReactNode;
  testId?: string;
}

export function Banner({
  tone,
  title,
  description,
  role = tone === 'error' ? 'alert' : 'status',
  actions,
  testId,
}: BannerProps) {
  return (
    <div className={`banner banner-${tone}`} role={role} data-testid={testId}>
      <div>
        <strong>{title}</strong>
        {description ? <span> — {description}</span> : null}
      </div>
      {actions ? <div className="banner-actions">{actions}</div> : null}
    </div>
  );
}
