import { Badge } from '../../components/Badge';
import type { ContextSource } from '../../types';

interface ContextPanelProps {
  sources: ContextSource[];
  screenContextOptIn: boolean;
  onToggleScreenContext: (optIn: boolean) => void;
}

function getSourceTypeLabel(type: ContextSource['type']): string {
  switch (type) {
    case 'course_syllabus':
      return 'Syllabus';
    case 'lecture_notes':
      return 'Lecture Notes';
    case 'academic_calendar':
      return 'Calendar';
    case 'screen_capture':
      return 'Screen Context';
  }
}

export function ContextPanel({
  sources,
  screenContextOptIn,
  onToggleScreenContext,
}: ContextPanelProps) {
  return (
    <section
      id="context-panel"
      className="card"
      aria-labelledby="context-panel-title"
    >
      <div className="card-header">
        <h2 id="context-panel-title" className="card-title">
          Context &amp; Grounding Sources
        </h2>
        <Badge
          tone={screenContextOptIn ? 'warning' : 'success'}
          testId="screen-context-badge"
        >
          {screenContextOptIn ? 'Screen Context: ON' : 'Screen Context: OFF'}
        </Badge>
      </div>

      <div className="consent-box">
        <div className="toggle-row" style={{ padding: 0, borderBottom: 'none' }}>
          <div>
            <label htmlFor="screen-context-opt-in" className="item-title">
              Explicit Screen-Context Sharing (OFF by default)
            </label>
            <p className="item-body">
              Screen context is never captured or attached unless you explicitly
              opt in. Turn off anytime to remove screen context from the session.
            </p>
          </div>
          <input
            id="screen-context-opt-in"
            type="checkbox"
            checked={screenContextOptIn}
            onChange={(e) => onToggleScreenContext(e.target.checked)}
            aria-label="Enable explicit screen-context sharing"
            data-testid="toggle-screen-context"
          />
        </div>
      </div>

      <ul className="context-list" aria-label="Available context sources">
        {sources.map((source) => (
          <li
            key={source.id}
            className="context-item"
            data-testid={`context-source-${source.id}`}
          >
            <div className="context-item-header">
              <h3 className="item-title">{source.title}</h3>
              <Badge tone={source.active ? 'brand' : 'neutral'}>
                {getSourceTypeLabel(source.type)}
              </Badge>
            </div>
            <p className="item-body">{source.excerpt}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
