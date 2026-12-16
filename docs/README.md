# AECS docs site

The Starlight (Astro) site for [owenob1.github.io/aecs-1](https://owenob1.github.io/aecs-1/).
Deployed by `.github/workflows/deploy-docs.yml` on every push to `main`.

The pages under `src/content/docs/specs/` and `src/content/docs/guides/` are generated
from `../specs/` and `../guides/`. After editing those sources, run
`node scripts/sync-docs-pages.mjs` from the repository root. Do not hand-edit the
generated pages. The landing page, `reference/` and `storage/` pages are written by hand;
the storage pages embed the files in `../examples/storage/` verbatim, and a test checks
that they match.

```bash
pnpm install --frozen-lockfile
pnpm dev      # http://localhost:4321/aecs
pnpm build    # -> ./dist
```
