import { expect, it } from "vitest";
import { clock, duration } from "./format";

it("formats clock times", () => {
  expect(clock(0)).toBe("00:00:00");
  expect(clock(3723999)).toBe("01:02:03");
  expect(clock(-5)).toBe("00:00:00");
});

it("formats durations", () => {
  expect(duration(4000)).toBe("4 s");
  expect(duration(95000)).toBe("1 min 35 s");
  expect(duration(120000)).toBe("2 min");
  expect(duration(3_900_000)).toBe("1 h 5 min");
});
