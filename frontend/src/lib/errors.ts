/**
 * A lazily loaded page whose file is gone: the site was redeployed while this tab was
 * open, and the old build's chunk names no longer exist. Reloading fetches the new build.
 * Each browser words it differently.
 */
export function isChunkLoadError(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  return (
    error.name === "ChunkLoadError" ||
    /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module/i.test(
      error.message,
    )
  );
}
