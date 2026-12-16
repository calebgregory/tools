---
package: code
---
# Architectural patterns

## Prefer reference over restatement

When documenting anything — code, configuration, processes, systems — link to the canonical source rather than restating what it says. This applies to READMEs, comments, docstrings, and any explanatory prose.

Duplication creates a sync burden: now two things must be kept in agreement. Instead, tell the reader *where* to look, not *what* they'll see. Trust that the source material is readable.

Call-site comments are the common offender: a comment beside `apply(value, flag)` should say what is
true *here* (where the argument comes from, why this site passes it) and point at the callee for how it
is used. Restating the callee's internal logic at every caller duplicates it as many times as it has
callers, and each copy goes stale on its own schedule.

## Document a module by itself; push context upward

A module's docstrings describe *that module* — what it is and the non-obvious constraints on using it — not its consumers. References to who calls a module, which test exercises it, or how it fits a larger workflow drift silently: the consumer changes and no one thinks to edit the docstring. Keep module and function docstrings sparse — state what the thing is and any constraints, and trust the code (and a descriptive signature) to show what it does.

Cross-module and architectural context — how the pieces integrate, why a package is structured the way it is, shared invariants — belongs in a README higher in the hierarchy, stated once. Define each top-level submodule *conceptually* there; don't recreate the directory tree (that duplicates the filesystem and carries the same sync burden — see "Prefer reference over restatement").

## Separate computation from side effects (functional core, imperative shell)

- Functions that compute or transform data should return results, not perform I/O (printing, file writes, network calls) directly.  Centralize side effects in a thin imperative shell that calls pure functions and acts on their return values.  A pure function's output depends only on its inputs and it produces no observable side effects — this makes it easier to test, compose, and reason about.

## Think of a pipeline step as returning a value, not as writing files

A step's result is the value its function returns for its inputs. When the data is too large to pass
around, the function writes it to storage and returns a reference to it. The reference stands for the
value, so treat the stored data as immutable: changing or moving it changes a value that a caller may
already hold.

Pass the returned value to the next step. Don't rebuild the path or list a directory to find out what a
step produced. A failed step can leave files behind, but it raised an exception, so it returned no value
and there is nothing to pass on.

```py
# good: the next step gets exactly what the successful calls returned
shards = [build_shard(partition) for partition in partitions]
report = summarize(shards)

# bad: the next step reads whatever is in the directory, a failed attempt's files included
for partition in partitions:
    build_shard(partition, output_dir)
report = summarize(list_files(output_dir))
```

## Match function signatures to semantic purpose

Two principles are in tension:

- **Minimize data dependence**: Functions should depend only on what they need, limiting blast radius from upstream changes.
- **Signatures communicate intent**: `xf_vehicle_to_selected(vehicle: Vehicle) -> SelectedVehicle` immediately conveys "this converts a Vehicle object to a SelectedVehicle".

Resolution: For **type conversion functions** whose purpose is transforming between domain types, accept the source type. The function's identity is defined by the types it's transforming between. Decomposing to primitives just rewrites the constructor and loses semantic meaning.

For **utility functions** that operate on data incidentally, minimize dependence--don't accept a composite type just because that's where the data came from.

Heuristic: Would changing the input type change what the function conceptually does? If yes, use the domain type. If no, use minimal data.

## Colocate conversion logic with the target type

When converting between domain types, define the conversion function in the module that owns the target type. The module that defines `SelectedVehicle` should also define `xf_vehicle_to_selected(vehicle: Vehicle) -> SelectedVehicle`.

## Keep generic utilities domain-agnostic

Shared/utility code should not know about domain-specific data structures. Emit generic identifiers (like row IDs, primary keys) and let consumers resolve them to domain objects. This keeps utilities reusable and avoids coupling layers.

## Prefer ID-based event payloads over full object serialization

For bulk operations across boundaries (JS/Python, client/server), emit lightweight identifiers rather than serializing full objects. The receiver maintains a lookup and resolves IDs locally. Benefits:

- Faster transfer (IDs are small)
- Separation of concerns (sender doesn't know receiver's data needs)
- Flexibility (receiver can look up exactly what it needs)

## Use pre-built lookups for bulk resolution

When you'll need to resolve IDs to objects in bulk, build the lookup dict upfront at data load time rather than fetching on-demand. The data is already in memory; index it once and reuse.

## Decouple async actions from data flow

For operations that trigger state changes, consider fire-and-forget with event-based data flow rather than awaiting return values. The action triggers the work; an event delivers the result. This avoids blocking on slow serialization and keeps the action fast.

## Derive scratch directories deterministically at call time

When a function writes to a scratch/temp directory, construct the path inside the function body — not at module level. Derive a deterministic subdirectory name from the function's inputs (e.g., hashing the input sources) so that concurrent invocations with different inputs don't collide on the same filesystem.

## Organize modules feature-first when there are parallel layers

When a package has parallel layers per feature (e.g. an `api` module and a `cli` module per feature, possibly later an `mcp` module too), group by feature, not by layer:

```
# preferred (feature-first)
src/pkg/
  feat_a/
    api.py
    cli.py
  feat_b/
    api.py
    cli.py
  cli/__main__.py    # imports feat_a.cli, feat_b.cli and dispatches

# avoid (layer-first)
src/pkg/
  api/
    feat_a.py
    feat_b.py
  cli/
    feat_a.py
    feat_b.py
```

This keeps everything for a feature physically together — adding or removing a feature is a one-directory change. Adding a third surface (e.g. an MCP server alongside the CLI) becomes another thin shell that imports from the feature dirs. The dispatcher (e.g. `cli/__main__.py`, `mcp/server.py`) is the only layer-named module; it imports per-feature submodules and registers them.

## Carry facts on records; don't parse them out of paths or names

When a stage knows a fact about a file or object, record it on the record (a typed metadata slot holding
a small attrs object, so attributes can be added without changing the slot's type), and have later stages
read the attribute. Reading a fact back out of a directory or file name is brittle. The record is part of
the value the stage returns; the path only says where the data is stored.

## Put a pipeline-wide value in the module that owns the output's conventions

A value that a whole pipeline's output depends on (a file size target) lives in the higher-level module
that owns the output's conventions, not beside the one step that applies it.

## Don't design for a dead consumer, and don't add hooks for one caller

Don't constrain a design for a consumer nobody uses any more. Don't add a hook to a shared abstraction
when the one pipeline that needs the step can do it itself after the shared call returns.

## Keep one copy of a rule; if the dependencies force a second, test them for parity

A rule here is knowledge that code applies in more than one place: a mapping from labels to column
names, the spelling of a partition value, the predicate that selects a customer's rows. Give each rule one
home, in a module that every user of the rule can import.

A copy usually appears when a library low in the dependency graph needs a rule that lives in a library
that depends on it. For example, a `locations` library maps dataset names to storage paths, and a
`domain` library, which imports `locations`, defines which rows each customer may see. If `locations`
also offers `read_dataframe(customer)`, it needs the row rule, cannot import `domain`, and ends up with
its own copy. Before you copy, ask why the low library needs the rule at all. Here it needs the rule only
because it reads data, which is its callers' job. Moving the reading up to the callers, or moving the
rule down into `locations`, leaves one copy. That is the fix to aim for.

Sometimes that refactor is too large for the task at hand, and doing it would stall the task. Then use a
copy as a provisional workaround, and record the refactor as a follow-up task for a cooldown, so the copy
does not become permanent by default. While the copy exists, keep it private (`_`-prefixed) to the module
that needs it, and point every other user at the rule's home. Add a parity test: a test in a project that
can import both modules, which asserts that the copy and the original agree. A parity test may read the
copy's private names. Comparing the two copies is its whole purpose, so it is the one test outside the
copy's own module that may reach inside.

## Split a large module into a package without moving its consumers

When a module file grows too large, turn it into a package of the same name: `git mv` the file to
`<name>/core.py` (or split it by concept into several submodules) in a commit of its own, so blame follows
it, and have `<name>/__init__.py` re-export the module's public names, listed by name. Mark them as
re-exports the way the library already does: some list them in `__all__`, others import each name with
`# noqa: F401`. Every `import <name>` and `<name>.<thing>` keeps working, so no consumer changes.

A submodule that pulls in a heavy dependency (pyarrow, Spark) stays out of `__init__.py`. Its callers
import it by its full path (`<name>.filter`), so importing the package stays cheap for everyone else.

Keep the module's name, even if a better one occurs to you while you split it. A rename makes every
importer change for little gain.

## A module can implement a protocol

When several implementations of one interface hold no state, write each as a plain module of functions
and describe the interface as a `ty.Protocol`. Type checkers accept a module whose top-level functions
match the protocol's methods, so a small registry can hand out modules as protocol instances, and no
class or instance exists only to group functions.

```py
# kinds/__init__.py
from . import markdown, python


class Kind(ty.Protocol):
    def code_regions(self, text: str) -> list[CodeRegion]: ...
    def marker_pattern(self) -> re.Pattern[str]: ...


_KINDS: ty.Final[dict[FileKind, Kind]] = {"python": python, "markdown": markdown}


def get(kind: FileKind) -> Kind:
    return _KINDS[kind]
```

The shared code then calls `kinds.get(kind).code_regions(text)` and never branches on which kind it has.

