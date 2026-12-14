import { describe, expect, it } from "vitest";
import { PASTE_LIMIT, approxTokens, copyText, promptSize } from "./handoff";

describe("promptSize", () => {
  it("counts characters, words and estimated tokens", () => {
    expect(promptSize("[00:00:01] Hello there\n[00:00:05] General")).toEqual({
      chars: 41,
      words: 5,
      tokens: 11,
      tooLong: false,
    });
  });

  it("flags a prompt too long to paste", () => {
    expect(promptSize("x".repeat(PASTE_LIMIT)).tooLong).toBe(false);
    expect(promptSize("x".repeat(PASTE_LIMIT + 1)).tooLong).toBe(true);
  });

  it("rounds big token counts", () => {
    expect(approxTokens(promptSize("x".repeat(400)))).toBe("about 100 tokens");
    expect(approxTokens(promptSize("x".repeat(101_234)))).toBe("about 25,500 tokens");
  });
});

describe("copyText", () => {
  it("copies with the clipboard API", async () => {
    let copied = "";
    const result = await copyText("prompt", { writeText: async (t: string) => void (copied = t) });
    expect(result).toBe("copied");
    expect(copied).toBe("prompt");
  });

  it("reports when there is no clipboard (not a secure page)", async () => {
    expect(await copyText("prompt", null)).toBe("unavailable");
  });

  it("reports when the browser refuses", async () => {
    const refuse = { writeText: () => Promise.reject(new DOMException("denied", "NotAllowedError")) };
    expect(await copyText("prompt", refuse)).toBe("failed");
  });
});
