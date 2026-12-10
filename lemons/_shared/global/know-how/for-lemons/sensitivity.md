---
load-when:
  - edit: '~/tools/principles/**'
  - edit: '~/tools/lemons/_shared/global/know-how/for-lemons/**'
  - edit: '~/tools/lemons/_shared/global/packages/**'
---
# Sensitivity

What may go in a file committed to a public repo, such as `~/tools/principles/` or
`know-how/for-lemons/`.

## The name `ds-monorepo` may appear in public files

Caleb has decided that the name of his work repo, `ds-monorepo`, may appear in publicly committed
files: frontmatter that matches a `~/work/ds-monorepo*` folder, or a rule that says which repo it is
about. The name tells an adversary nothing of use. The repo's contents are protected by GitHub's
authentication, which we trust to stay secure, so knowing the name gives no access to them.

This covers the name only. Facts about what is inside the repo (its libraries' APIs, its
infrastructure, hosts, resource IDs) still go in `know-how/private.md`, which is gitignored.

## Package names: published ones may appear, unpublished ones may not

Some of the monorepo's libraries are open source and published on PyPI: `thds.core`, `thds.adls`,
`thds.mops`, `thds.humenc`, `thds.termtools` and others. Their names may appear in public files. The
name of an unpublished internal package may not. Written beside an install command, such a name
invites dependency confusion: someone registers it on PyPI, and an install that looks there picks up
their package. When you can't tell whether a package is published, treat it as unpublished.

Know-how about using any of these libraries, published or not (how to run `mops` on k8s, which
`thds.adls` helper to call), still goes in `know-how/private.md`. How we use a library says more about
our systems than the library's public docs do, so keep it private regardless.
