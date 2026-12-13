// Runs on the audio thread. Mixes each input down to mono and posts it to the
// page in ~85 ms batches. The audio thread is not throttled in background tabs.
class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.size = 4096;
    this.buf = new Float32Array(this.size);
    this.n = 0;
  }

  process(inputs) {
    const input = inputs[0];
    const frames = input && input.length ? input[0].length : 128;
    for (let i = 0; i < frames; i++) {
      let v = 0;
      if (input && input.length) {
        for (let c = 0; c < input.length; c++) v += input[c][i];
        v /= input.length;
      }
      this.buf[this.n++] = v;
      if (this.n === this.size) {
        this.port.postMessage(this.buf, [this.buf.buffer]);
        this.buf = new Float32Array(this.size);
        this.n = 0;
      }
    }
    return true;
  }
}

registerProcessor("lectern-capture", CaptureProcessor);
