/// <reference types="svelte" />
/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_SOURCE_URL?: string;
}

interface Window {
  /** Dev builds only: supply a MediaStream instead of the tab picker (used by tests). */
  __lecternTestSource?: () => Promise<MediaStream> | MediaStream;
}
