interface LoadingStateProps {
  title?: string;
  description?: string;
  testId?: string;
}

export function LoadingState({
  title = 'Loading workspace…',
  description = 'Preparing voice session controls and academic context.',
  testId,
}: LoadingStateProps) {
  return (
    <div className="loading-state" role="status" aria-live="polite" data-testid={testId}>
      <h3>{title}</h3>
      <p>{description}</p>
    </div>
  );
}
