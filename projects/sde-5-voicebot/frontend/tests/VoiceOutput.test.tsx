import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { VoiceOutput } from '../src/components/VoiceOutput';

afterEach(() => vi.unstubAllGlobals());

function setup() {
  const synth = Object.assign(new EventTarget(), {
    getVoices: vi.fn(() => [{}]), speak: vi.fn(), cancel: vi.fn(),
  });
  vi.stubGlobal('speechSynthesis', synth);
  vi.stubGlobal('SpeechSynthesisUtterance', class {
    constructor(public text: string) {}
  });
  return synth;
}

test('opt in, deduplicate replies, stop and disable', () => {
  const synth = setup();
  const view = render(<VoiceOutput reply={{ id: 'old', text: 'ignored' }} />);
  fireEvent.click(screen.getByLabelText('Speak replies'));
  expect(synth.speak).not.toHaveBeenCalled();
  const reply = { id: 'one', text: 'Review your reminder.' };
  view.rerender(<VoiceOutput reply={reply} />);
  view.rerender(<VoiceOutput reply={{ ...reply }} />);
  expect(synth.speak).toHaveBeenCalledTimes(1);
  expect(synth.speak.mock.calls[0][0].text).toBe(reply.text);
  fireEvent.click(screen.getByRole('button', { name: 'Stop speaking' }));
  expect(synth.cancel).toHaveBeenCalledTimes(1);
  view.rerender(<VoiceOutput reply={{ ...reply, id: 'two' }} />);
  fireEvent.click(screen.getByLabelText('Speak replies'));
  expect(synth.cancel).toHaveBeenCalledTimes(2);
});

test('handles missing and late voices, speech failure and cleanup', () => {
  const synth = setup();
  synth.getVoices.mockReturnValueOnce([]);
  const view = render(<VoiceOutput reply={null} />);
  expect(screen.getByLabelText('Speak replies')).toBeDisabled();
  act(() => { synth.dispatchEvent(new Event('voiceschanged')); });
  fireEvent.click(screen.getByLabelText('Speak replies'));
  view.rerender(<VoiceOutput reply={{ id: 'a', text: 'answer' }} />);
  act(() => synth.speak.mock.calls[0][0].onerror());
  expect(screen.getByRole('alert')).toHaveTextContent('playback failed');
  view.rerender(<VoiceOutput reply={{ id: 'b', text: 'second' }} />);
  view.unmount();
  expect(synth.cancel).toHaveBeenCalled();
});

test('unsupported browser keeps visible reply', () => {
  vi.stubGlobal('speechSynthesis', undefined);
  render(<VoiceOutput reply={{ id: 'a', text: 'answer' }} />);
  expect(screen.getByText('answer')).toBeVisible();
  expect(screen.getByLabelText('Speak replies')).toBeDisabled();
});
