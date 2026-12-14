import { render, screen } from '@testing-library/react';
import { expect, test } from 'vitest';
import { VoiceOutput } from '../src/components/VoiceOutput';

test('links appear only on the reply supported by that source', () => {
  const source = { title: 'ICC: Final result', url: 'https://www.icc-cricket.com/news/result' };
  const reply = { id: 'first', text: 'India finished as runners-up.', sources: [source] };
  const view = render(<VoiceOutput reply={reply} />);
  expect(screen.getByRole('link', { name: source.title })).toHaveAttribute('href', source.url);
  expect(screen.getByRole('status')).toHaveTextContent(reply.text);
  view.rerender(<VoiceOutput reply={{ id: 'second', text: 'Unverified' }} />);
  expect(screen.queryByRole('link')).toBeNull();
});
