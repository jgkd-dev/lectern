/**
 * Streaming downsampler to 16 kHz mono, the rate Whisper uses. Averages the
 * input samples that fall in each output sample (a box low-pass filter), which
 * is enough for speech. State carries across blocks, so chunk edges are seamless.
 */
export const TARGET_RATE = 16000;

export class Resampler {
  private readonly ratio: number;
  private next: number; // input-sample index at which the next output sample is due
  private acc = 0;
  private accN = 0;
  private consumed = 0; // input samples seen before the current block

  constructor(
    readonly inputRate: number,
    readonly outputRate = TARGET_RATE,
  ) {
    if (inputRate < outputRate) throw new Error(`input rate ${inputRate} is below ${outputRate}`);
    this.ratio = inputRate / outputRate;
    this.next = this.ratio;
  }

  push(input: Float32Array): Float32Array {
    if (this.ratio === 1) return input.slice();
    const out = new Float32Array(Math.ceil(input.length / this.ratio) + 2);
    let n = 0;
    for (let i = 0; i < input.length; i++) {
      this.acc += input[i];
      this.accN++;
      if (this.consumed + i + 1 >= this.next) {
        out[n++] = this.acc / this.accN;
        this.acc = 0;
        this.accN = 0;
        this.next += this.ratio;
      }
    }
    this.consumed += input.length;
    return out.slice(0, n);
  }
}
