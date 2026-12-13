import { describe, expect, it } from "vitest";
import { Chunker, type RawChunk } from "./chunker";
import { Resampler } from "./resample";
import { encodeWav } from "./wav";

const sine = (n: number, rate: number, freq: number, amp = 0.5) =>
  Float32Array.from({ length: n }, (_, i) => amp * Math.sin((2 * Math.PI * freq * i) / rate));

describe("Resampler", () => {
  it("turns 48 kHz into 16 kHz across uneven blocks without losing samples", () => {
    const r = new Resampler(48000);
    const input = sine(48000, 48000, 440);
    let total = 0;
    for (let i = 0; i < input.length; ) {
      const size = 100 + (i % 977); // awkward block sizes
      total += r.push(input.subarray(i, i + size)).length;
      i += size;
    }
    expect(total).toBe(16000);
  });

  it("handles 44.1 kHz", () => {
    const r = new Resampler(44100);
    let total = 0;
    for (let i = 0; i < 10; i++) total += r.push(new Float32Array(4410)).length;
    expect(Math.abs(total - 16000)).toBeLessThanOrEqual(1);
  });

  it("keeps a speech-band tone", () => {
    const out = new Resampler(48000).push(sine(48000, 48000, 300));
    const rms = Math.sqrt(out.reduce((a, v) => a + v * v, 0) / out.length);
    expect(rms).toBeGreaterThan(0.3); // 0.5 amplitude sine has rms 0.354
  });

  it("passes 16 kHz through and refuses lower rates", () => {
    expect(new Resampler(16000).push(new Float32Array([1, 2])).length).toBe(2);
    expect(() => new Resampler(8000)).toThrow();
  });
});

describe("encodeWav", () => {
  it("writes a valid 16-bit mono header and clamps samples", () => {
    const buf = encodeWav(new Float32Array([0, 1, -1, 2, -2]), 16000);
    const v = new DataView(buf);
    const tag = (o: number) => String.fromCharCode(...new Uint8Array(buf, o, 4));
    expect(tag(0)).toBe("RIFF");
    expect(tag(8)).toBe("WAVE");
    expect(v.getUint16(22, true)).toBe(1);
    expect(v.getUint32(24, true)).toBe(16000);
    expect(v.getUint16(34, true)).toBe(16);
    expect(v.getUint32(40, true)).toBe(10);
    expect(buf.byteLength).toBe(54);
    expect([1, 2, 3, 4].map((i) => v.getInt16(44 + i * 2, true))).toEqual([32767, -32768, 32767, -32768]);
  });
});

describe("Chunker", () => {
  const rate = 1000; // small rate keeps tests fast; logic is rate independent

  it("cuts at the quietest point between min and max", () => {
    const c = new Chunker({ rate, minSeconds: 12, maxSeconds: 17, frameMs: 100 });
    const loud = sine(20 * rate, rate, 50);
    loud.fill(0, 14000, 14300); // a pause at 14.0-14.3 s
    const chunks = c.push(loud);
    expect(chunks).toHaveLength(1);
    const cutAt = chunks[0].samples.length;
    expect(cutAt).toBeGreaterThanOrEqual(14000);
    expect(cutAt).toBeLessThanOrEqual(14300);
  });

  it("never loses or duplicates a sample", () => {
    const c = new Chunker({ rate, minSeconds: 12, maxSeconds: 17 });
    const n = 100 * rate + 123;
    const input = Float32Array.from({ length: n }, (_, i) => i);
    const out: RawChunk[] = [];
    for (let i = 0; i < n; i += 777) out.push(...c.push(input.subarray(i, i + 777)));
    const last = c.flush();
    if (last) out.push(last);
    const joined = out.flatMap((ch) => Array.from(ch.samples));
    expect(joined.length).toBe(n);
    expect(joined.every((v, i) => v === i)).toBe(true);
    out.forEach((ch, i) => {
      expect(ch.index).toBe(i);
      if (i > 0) expect(ch.startSample).toBe(out[i - 1].startSample + out[i - 1].samples.length);
    });
    for (const ch of out.slice(0, -1)) {
      expect(ch.samples.length).toBeGreaterThanOrEqual(12 * rate);
      expect(ch.samples.length).toBeLessThanOrEqual(17 * rate);
    }
  });

  it("flushes nothing when empty", () => {
    expect(new Chunker({ rate }).flush()).toBeNull();
  });
});

describe("Chunker.peek", () => {
  it("shows the chunk in progress without cutting it", () => {
    const c = new Chunker({ rate: 1000 });
    c.push(new Float32Array(20000).fill(0.1)); // one chunk cut, remainder buffered
    const p = c.peek()!;
    expect(p.index).toBe(1);
    expect(p.startSample + p.samples.length).toBe(20000);
    expect(c.peek()!.samples.length).toBe(p.samples.length);
    expect(c.flush()!.samples.length).toBe(p.samples.length);
  });
});
