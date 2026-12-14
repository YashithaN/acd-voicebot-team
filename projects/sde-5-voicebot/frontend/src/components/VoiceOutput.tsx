import { useCallback, useEffect, useRef, useState } from 'react';

import type { AssistantReply } from '../types';

export function VoiceOutput({ reply }: { reply: AssistantReply | null }) {
  const synth = window.speechSynthesis;
  const [enabled, setEnabled] = useState(false);
  const [available, setAvailable] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [failed, setFailed] = useState(false);
  const seen = useRef(new Set<string>());
  const active = useRef<SpeechSynthesisUtterance | null>(null);

  const stop = useCallback(() => {
    if (!active.current) return;
    active.current = null;
    synth.cancel();
    setSpeaking(false);
    window.dispatchEvent(new Event('voicebot-speech-end'));
  }, [synth]);

  useEffect(() => {
    if (!synth || typeof SpeechSynthesisUtterance === 'undefined') return;
    const refresh = () => {
      const ready = synth.getVoices().length > 0;
      setAvailable(ready);
      if (!ready) {
        setEnabled(false);
        stop();
      }
    };
    refresh();
    synth.addEventListener('voiceschanged', refresh);
    return () => {
      synth.removeEventListener('voiceschanged', refresh);
      stop();
    };
  }, [synth, stop]);

  useEffect(() => {
    if (!reply) {
      stop();
      return;
    }
    if (seen.current.has(reply.id)) return;
    seen.current.add(reply.id);
    if (!enabled || !available || !reply.text.trim()) return;
    stop();
    const speech = new SpeechSynthesisUtterance(reply.text);
    active.current = speech;
    const finish = (error: boolean) => {
      if (active.current !== speech) return;
      active.current = null;
      setFailed(error);
      setSpeaking(false);
      window.dispatchEvent(new Event('voicebot-speech-end'));
    };
    speech.onend = () => finish(false);
    speech.onerror = () => finish(true);
    setFailed(false);
    setSpeaking(true);
    window.dispatchEvent(new Event('voicebot-speech-start'));
    try {
      synth.speak(speech);
    } catch {
      finish(true);
    }
  }, [reply, available, enabled, stop, synth]);

  return (
    <section className="card" aria-label="Assistant voice">
      <h2 className="card-title">Assistant voice</h2>
      <div className="btn-group">
        <label><input type="checkbox" checked={enabled} disabled={!available}
          onChange={event => {
            setEnabled(event.target.checked);
            if (!event.target.checked) stop();
          }} /> Speak replies</label>
        <button className="btn btn-sm" type="button" disabled={!speaking}
          onClick={stop}>Stop speaking</button>
      </div>
      {!available && <p>No browser voices available. Replies remain visible.</p>}
      {failed && <p role="alert">Speech playback failed.</p>}
      {reply && <p role="status">{reply.text}</p>}
      {reply?.sources?.length ? (
        <nav aria-label="Answer sources">
          <strong>Sources</strong>
          <ul>
            {reply.sources.map(({ title, url }) => (
              <li key={url}>
                <a href={url} target="_blank" rel="noopener noreferrer">{title}</a>
              </li>
            ))}
          </ul>
        </nav>
      ) : null}
    </section>
  );
}
