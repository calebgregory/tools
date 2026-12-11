---
package: core
load-when:
  - edit: '~/tools/docs/**'
  - create: '~/tools/docs/**'
---
# Docs

The docs Caleb's lemons work from: rules for how to work, and facts about the tools and systems they work
with. This file says how they are organized and why, and where a new entry goes.

## Where an entry goes

First decide whether the entry is a rule or a fact.

- A rule is a judgment that could have gone another way: "prefer explicit data flow", "don't commit
  without Caleb's review". A rule doesn't determine an outcome; it constrains the path to one. It is
  defended with reasons, and it changes when Caleb changes his mind.
- A fact is true because of how something behaves: "a DuckDB `CREATE VIEW` can't take a bound
  parameter", "BSD `sed` has no `\b`". It is checked, and it goes stale when the tool changes.

Then put it in the folder for what it is about:

| Folder | Holds | Public? |
|---|---|---|
| `craft/` | rules for making things that hold anywhere: code, tests, prose, plans | yes |
| `lemons/` | how a lemon works with Caleb and with other lemons: his rules for working with him, the lemon system (lemonaid, briefs, reviews, HQ, marj), his conventions | yes |
| `tools/` | facts about public tools and libraries, one file per kind of tool (`search.md`, `shell.md`, `data-processing.md`), or per tool when the know-how belongs to one tool (`git.md`, `argh.md`) | yes |
| `private/` | facts about Caleb's work systems, one file per topic: the ds-monorepo libraries and conventions, mops and k8s, compute on pods, Databricks | no: gitignored |

Many entries are both: a general rule shown with a work API. Split them: the rule goes in `craft/` or
`tools/`, and the API in `private/`.

Everything but `private/` is in a public GitHub repo. [`lemons/sensitivity.md`](lemons/sensitivity.md)
says which work names may appear there.

## How a doc reaches lemons

- In lemonaid's `classic` docs mode, a lemon loads every doc that [`index.md`](index.md) imports, at
  start. List every new doc there.
- lemonaid's doc delivery reads each doc's frontmatter (`[docs] roots` is this folder): `package` says
  which lemons get it at start, and `load-when` names the commands, edits and prompts that bring it, or
  one of its sections, back when a lemon is about to need it. [`packages/`](packages/) declares the
  shared packages. lemonaid's `docs/doc-delivery.md` has the keys.
- Give a new doc frontmatter: copy a neighbor's. A trigger's `section` must match a heading exactly;
  after editing frontmatter, run `~/tools/scripts/dev/lemonaid-docs/section-check`, and read
  `lemonaid docs table`.
