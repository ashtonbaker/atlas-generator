# Initial repository validation

The repository imports the v11 cached renderer, with its existing map styling and study-river emphasis. The scripts were consolidated without replacing the geographic algorithms. The batch configuration path was corrected, and the terrain downloader now additionally produces the original tile ZIP required by the renderer.

Validated in the existing Python 3.13 environment using `uv run --no-sync` with the preinstalled dependencies:

- Four offline regression tests passed: geometry round-trip/stable ID, atomic write behavior, local Overture filter, synthetic rendering with identical canvas sizes, study-river emphasis, warm cache reuse, style-triggered invalidation and corrupt-cache rejection.
- Switzerland and Italy both rendered front/reveal successfully from the shipped demo caches without opening original GIS data. Both sets of PNGs were fully decoded. Seven and five study rivers respectively were emphasized; no requested labels or neighbor labels were reported as unplaced. Render times were 2.95 and 3.52 seconds on this environment, respectively.

Not validated: clean installation, remote GitHub Actions execution, new terrain download, or global regeneration. An offline `uv lock` attempt failed because dependencies such as Fiona were not in the uv cache. Generate and commit the lockfile on a network-connected machine. The new terrain-download ZIP output is a compatibility fix, not a tested live acquisition. The demo geometry includes third-party derived data and is a separate local-use archive, not a Git-tracked fixture.
