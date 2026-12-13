/**
 * Splits a continuous 16 kHz stream into chunks of about 15 s. Instead of a
 * hard cut, each chunk ends at the quietest moment between minSeconds and
 * maxSeconds, so words are rarely split across chunks. Nothing is dropped or
 * overlapped: every input sample lands in exactly one chunk.
 */
export interface ChunkerOptions {
  rate?: number;
  minSeconds?: number;
  maxSeconds?: number;
  frameMs?: number;
}

export interface RawChunk {
  index: number; // 0, 1, 2… within this capture run
  startSample: number; // offset of the first sample from the start of the run
  samples: Float32Array;
}

export class Chunker {
  readonly rate: number;
  private readonly min: number;
  private readonly max: number;
  private readonly frame: number;
  private buf: Float32Array;
  private len = 0;
  private index = 0;
  private start = 0;

  constructor(opts: ChunkerOptions = {}) {
    this.rate = opts.rate ?? 16000;
    this.min = Math.round((opts.minSeconds ?? 12) * this.rate);
    this.max = Math.round((opts.maxSeconds ?? 17) * this.rate);
    this.frame = Math.max(1, Math.round(((opts.frameMs ?? 100) / 1000) * this.rate));
    if (this.min + this.frame > this.max) throw new Error("minSeconds must be below maxSeconds");
    this.buf = new Float32Array(this.max * 2);
  }

  /** Seconds of audio waiting for the next cut. */
  get bufferedSeconds(): number {
    return this.len / this.rate;
  }

  push(samples: Float32Array): RawChunk[] {
    const out: RawChunk[] = [];
    let offset = 0;
    while (offset < samples.length) {
      const take = Math.min(samples.length - offset, this.max - this.len);
      this.buf.set(samples.subarray(offset, offset + take), this.len);
      this.len += take;
      offset += take;
      if (this.len >= this.max) out.push(this.cut(this.quietestCut()));
    }
    return out;
  }

  /** The chunk in progress, without cutting it (for crash checkpoints). */
  peek(): RawChunk | null {
    if (this.len === 0) return null;
    return { index: this.index, startSample: this.start, samples: this.buf.slice(0, this.len) };
  }

  /** Emit whatever is buffered (when capture stops). */
  flush(): RawChunk | null {
    if (this.len === 0) return null;
    return this.cut(this.len);
  }

  private quietestCut(): number {
    let best = this.max;
    let bestEnergy = Infinity;
    for (let s = this.min; s + this.frame <= this.max; s += this.frame) {
      let e = 0;
      for (let i = s; i < s + this.frame; i++) e += this.buf[i] * this.buf[i];
      // Prefer later frames on ties so chunks stay close to the maximum length.
      if (e <= bestEnergy) {
        bestEnergy = e;
        best = s + (this.frame >> 1);
      }
    }
    return best;
  }

  private cut(at: number): RawChunk {
    const chunk: RawChunk = { index: this.index++, startSample: this.start, samples: this.buf.slice(0, at) };
    this.buf.copyWithin(0, at, this.len);
    this.len -= at;
    this.start += at;
    return chunk;
  }
}
