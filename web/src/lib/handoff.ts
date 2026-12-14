// "Copy for your own model": size advice and copying, kept apart from the
// component so they can be tested.

/** Above this many characters (about 7,500 tokens) a paste is risky: some chat
 * boxes refuse or truncate it, and small local models may read only part. */
export const PASTE_LIMIT = 30_000;

export interface PromptSize {
  chars: number;
  words: number;
  /** A rough estimate (about four characters per token in English). */
  tokens: number;
  tooLong: boolean;
}

export function promptSize(text: string): PromptSize {
  const chars = text.length;
  const words = text.split(/\s+/).filter(Boolean).length;
  return { chars, words, tokens: Math.ceil(chars / 4), tooLong: chars > PASTE_LIMIT };
}

export type CopyResult = "copied" | "unavailable" | "failed";

/** Copy to the clipboard. The clipboard API only exists on secure pages
 * (https, or http on localhost); elsewhere the caller offers the download. */
export async function copyText(
  text: string,
  clipboard: Pick<Clipboard, "writeText"> | null = globalThis.navigator?.clipboard ?? null,
): Promise<CopyResult> {
  if (!clipboard?.writeText) return "unavailable";
  try {
    await clipboard.writeText(text);
    return "copied";
  } catch {
    return "failed";
  }
}

/** "about 25,000 tokens" */
export function approxTokens(size: PromptSize): string {
  const rounded = size.tokens < 1000 ? size.tokens : Math.round(size.tokens / 500) * 500;
  return `about ${rounded.toLocaleString("en-GB")} tokens`;
}
