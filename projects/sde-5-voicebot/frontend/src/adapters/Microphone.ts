import type { SessionStreamEvent, VoiceSession } from '../types';
import { toSafeError } from '../utils/formatters';

export async function openInput() {
  try {
    return await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'NotAllowedError') {
      throw toSafeError('PERMISSION_DENIED');
    }
    throw toSafeError('MICROPHONE_UNAVAILABLE');
  }
}

export class Microphone {
  private context?: AudioContext;
  private stream?: MediaStream;
  private node?: AudioWorkletNode;
  private socket?: WebSocket;
  private generation = 0;
  private sending = false;
  private running = false;
  private speaking = false;
  private speechStart = () => {
    this.speaking = true;
    this.setSending(this.running);
  };
  private speechEnd = () => {
    this.speaking = false;
    this.setSending(this.running);
  };
  private closed = false;
  private receive = (event: MessageEvent) => {
    try {
      const data = JSON.parse(event.data);
      if (data.type) this.listener?.(data);
      else this.ack?.(data);
    } catch {
      this.fail();
    }
  };
  private ack?: (state: VoiceSession) => void;
  private rejectPending?: () => void;
  listener?: (event: SessionStreamEvent) => void;

  async prepare() {
    const stream = await openInput();
    if (this.closed) {
      stream.getTracks().forEach(track => track.stop());
      throw toSafeError('MICROPHONE_UNAVAILABLE');
    }
    this.stream = stream;
    const track = stream.getAudioTracks()[0];
    track.onended = this.fail;
    track.enabled = false;
    window.addEventListener('voicebot-speech-start', this.speechStart);
    window.addEventListener('voicebot-speech-end', this.speechEnd);
    window.addEventListener('pagehide', this.fail);
    window.addEventListener('offline', this.fail);
    try {
      const ctx = new AudioContext({ sampleRate: 16000 });
      this.context = ctx;
      await ctx.resume();
      await ctx.audioWorklet.addModule(import.meta.env.BASE_URL + 'pcm-worklet.js');
      if (this.closed || track.readyState !== 'live' || ctx.sampleRate !== 16000) {
        throw new Error();
      }
      const node = new AudioWorkletNode(ctx, 'pcm-frames', {
        channelCount: 1, channelCountMode: 'explicit', numberOfOutputs: 0,
      });
      this.node = node;
      node.onprocessorerror = this.fail;
      node.port.onmessage = ({ data }) => {
        if (!this.sending || data.generation !== this.generation) return;
        const ws = this.socket;
        if (!ws || ws.readyState !== WebSocket.OPEN || ws.bufferedAmount > 32000) {
          this.fail();
          return;
        }
        ws.send(data.buffer);
      };
      ctx.createMediaStreamSource(stream).connect(node);
    } catch {
      this.close();
      throw toSafeError('MICROPHONE_UNAVAILABLE');
    }
  }

  connect(url: string) {
    if (this.closed) throw toSafeError('MICROPHONE_UNAVAILABLE');
    this.socket = new WebSocket(url, 'pcm16le.16000.mono.20ms');
    this.socket.onmessage = this.receive;
    this.socket.onclose = this.fail;
    this.socket.onerror = this.fail;
    return this.command('start');
  }

  private setSending(running: boolean) {
    this.running = running;
    const active = running && !this.speaking;
    this.sending = active;
    this.stream?.getAudioTracks().forEach(track => { track.enabled = active; });
    // Drop queued messages and incomplete frames from earlier capture periods.
    this.node?.port.postMessage(active ? ++this.generation : 0);
  }

  async command(command: 'start' | 'pause' | 'resume' | 'stop'): Promise<VoiceSession> {
    const socket = this.socket;
    if (!socket || this.closed || this.rejectPending) throw toSafeError('CAPTURE_LOST');
    if (command === 'pause' || command === 'stop') this.setSending(false);
    return new Promise<VoiceSession>((resolve, reject) => {
      if (command === 'stop') this.stream?.getTracks().forEach(track => track.stop());
      const timer = window.setTimeout(this.fail, command === 'stop' ? 95000 : 5000);
      this.rejectPending = () => {
        window.clearTimeout(timer);
        reject(toSafeError('CAPTURE_LOST'));
      };
      this.ack = state => {
        try {
          const expected = command === 'stop' ? 'stopped' : command === 'pause' ? 'paused' : 'running';
          if (state.audioState !== expected || state.isMockMode !== false) return this.fail();
          window.clearTimeout(timer);
          this.rejectPending = undefined;
          this.ack = undefined;
          if (expected === 'running') this.setSending(true);
          if (expected === 'stopped') this.close();
          resolve(state);
        } catch {
          this.fail();
        }
      };
      if (command !== 'start') {
        if (socket.readyState !== WebSocket.OPEN) return this.fail();
        socket.send(command);
      }
    });
  }

  private fail = () => {
    if (this.closed) return;
    this.close();
    this.listener?.({ type: 'session_state', audioState: 'stopped' });
    this.listener?.({ type: 'connection_state', connectionState: 'error',
      reconnectAttempts: 0, note: 'Microphone stream disconnected. Start a new session.' });
  };

  close() {
    if (this.closed) return;
    this.closed = true;
    this.sending = false;
    this.rejectPending?.();
    window.removeEventListener('voicebot-speech-start', this.speechStart);
    window.removeEventListener('voicebot-speech-end', this.speechEnd);
    window.removeEventListener('pagehide', this.fail);
    window.removeEventListener('offline', this.fail);
    this.stream?.getTracks().forEach(track => track.stop());
    this.node?.port.close();
    this.node?.disconnect();
    void this.context?.close();
    this.socket?.close();
  }
}
