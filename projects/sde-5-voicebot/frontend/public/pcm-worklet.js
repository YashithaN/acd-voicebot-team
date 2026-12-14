/* global AudioWorkletProcessor, registerProcessor, sampleRate */
class PcmFrames extends AudioWorkletProcessor {
  constructor() {
    super();
    if (sampleRate !== 16000) throw new Error('Expected 16 kHz');
    this.offset = 0;
    this.frame = new DataView(new ArrayBuffer(640));
    this.port.onmessage = ({ data }) => {
      this.generation = data;
      this.offset = 0;
    };
  }

  process(inputs) {
    const samples = inputs[0]?.[0];
    if (!samples || !this.generation) return true;
    for (const value of samples) {
      const sample = Math.max(-1, Math.min(1, value));
      this.frame.setInt16(this.offset, Math.round(sample * (sample < 0 ? 32768 : 32767)), true);
      this.offset += 2;
      if (this.offset === 640) {
        const buffer = this.frame.buffer;
        this.port.postMessage({ generation: this.generation, buffer }, [buffer]);
        this.frame = new DataView(new ArrayBuffer(640));
        this.offset = 0;
      }
    }
    return true;
  }
}

registerProcessor('pcm-frames', PcmFrames);
