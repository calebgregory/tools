---
package: code
load-when:
  - edit: '*.py'
reminder: "`import typing as ty`; return annotations everywhere; `ty.Final` on module constants; `_` on module-private names; `yield_` on generators."
---
# Coding best practices

## Avoid redundant information

- Do not write redundant or extraneous docstrings.  A docstring should not contain a restatement of the function signature.  If there is additional context or history that's important to know about the function, its intended use, or its limitations/constraints, include that.  But don't simply restate what the function signature already says.  Apply that energy into making sure your function signature is descriptive and semantically informative while remaining concise.

- Do not write comments that are a restatement of a function call or a log statement.

## Name a value for the reason it was chosen

> Part of _Code as documentation_

A name should carry the rule that produced the value. `selected`, `chosen`, `filtered`, `target` and
`result` say that a decision happened but not what it was, so the reader has to trace the sort, filter
or branch above to learn why this value and not another. Name the criterion instead, and the line
documents itself.

```py
# good:
sorted_claims = sorted(claims, key=_claim_recency_key, reverse=True)
most_recent_claim = sorted_claims[0]

# bad:
sorted_claims = sorted(claims, key=_claim_recency_key, reverse=True)
selected = sorted_claims[0]
```

When the criterion changes, rename the value with it. A name that states the rule goes wrong the moment
the rule does, which is what makes the drift visible in review.

The same holds for a condition or sub-expression that needs a comment to say what it means. Assign it
to a variable whose name says that, and drop the comment. The name stays beside the logic, and a comment
can drift from the code without anyone seeing it.

```py
# good:
bookings_overlap = booking.start < other.end and other.start < booking.end
if bookings_overlap:
    raise DoubleBookingError(booking, other)

# bad:
if booking.start < other.end and other.start < booking.end:  # the bookings overlap
    raise DoubleBookingError(booking, other)
```

## Name a thing with the usual word for its concept

Name a grouping for the data concept, not the filesystem one: for example, if you have a parquet dataset
partitioned by `membership`, name a `dict[partition, files-in-partition]` "by membership", not "by
directory".

Use the word people already use for the thing: a horizontal split of one dataset is a "shard", not a
"piece". When prose needs a new noun to carry a shape, draw the shape instead (see `writing-style.md`).

## Reduce visual clutter

- Prefer building complex data inline declaratively over imperatively extending.  Example:

```py
# good:
lines = [
    "",
    "Header:",
    *_header_content(),
    "",
    "Body:",
    *_body_content(),
]

# bad:
lines: list[str] = []

lines.append("")
lines.append("Header:")
lines.extend(_header_content())
lines.append("")
lines.append("Body:")
lines.extend(_body_content())
```

- Obviously, there are cases where you cannot avoid imperatively extending a complex data instance, for example, when you are conditionally building a data-instance in a for-loop.  Follow python idioms here, but prefer the in-line style.

- For multi-line text that's mostly prose, prefer a triple-quoted string with `textwrap.dedent` over a list of strings joined with `\n`.  Scalar interpolation is fine — use an f-string with `{var}` placeholders inline; the dedented form still reads as plain prose.  The list form is only justified when you need to splice a *multi-line dynamic chunk* (e.g. `*_header_content()`) into the surrounding text — that's the case the inline-list rule above is talking about.  Example:

```py
# good:
print(textwrap.dedent(
    f"""
    How to read this table — each row is one demographic field;
    each column counts patients whose two sources disagree on that field
    (out of {n_patients} total patients in the {sample_name} sample):

      only_in_a  patients where source A has values source B doesn't
      only_in_b  patients where source B has values source A doesn't
    """
))

# bad:
print("\n".join([
    "",
    "How to read this table — each row is one demographic field;",
    "each column counts patients whose two sources disagree on that field",
    f"(out of {n_patients} total patients in the {sample_name} sample):",
    "",
    "  only_in_a  patients where source A has values source B doesn't",
    "  only_in_b  patients where source B has values source A doesn't",
    "",
]))
```

## Make encapsulation clear

- Any function, type or constant that is not used outside of the module that defines it should be prefixed with a `_`.  This communicates to the reader that the function is not intended to be an externally-consumable API, which drastically affects how the reader will interpret the function's significance:  "is it _an externally-consumable API_, and therefore has a signature I am bound to in some way?  Or is it simply an internal implementation detail that can easily change?"

- A module's unit tests are the one consumer allowed to import its `_`-prefixed names. A test is part of the module's own maintenance, not an external consumer, and the test tree mirrors the source tree so the coupling is visible. Do not make a name public just so a test can reach it. The one other exception is a parity test that holds a provisional copy of a rule to the original (see "Keep one copy of a rule" in `architectural-patterns.md`).

## Name a generator for what it does: `yield_...`

A function that returns an `Iterator[T]` (a generator, or anything lazily produced) is named `yield_<things>` or `_yield_<things>`. The exception is a parenthetical, such as a reference implementation kept beside the real one for comparison, whose name should say what it is instead. The caller then sees at the call site that the values arrive one at a time and that the work happens as they are consumed, which is what decides whether the result can be iterated twice, held in a list, or passed on.

```py
# good:
def _yield_tables_of_whole_row_groups(chunk: _Chunk, row_group_size: int) -> ty.Iterator[pa.Table]: ...

for table in _yield_tables_of_whole_row_groups(chunk, size):
    writer.write_table(table, row_group_size=size)

# bad:
def _tables_of_whole_row_groups(chunk: _Chunk, row_group_size: int) -> ty.Iterator[pa.Table]: ...
```

## Prefer explicit data flow

- When a nested function needs to "return" a value to its enclosing scope, prefer passing that value as a function parameter rather than mutating a captured `nonlocal` variable. This makes data flow explicit.

- When returning multiple values from a function, prefer a NamedTuple over an anonymous tuple when the caller will benefit from named access (e.g., `result.confirmed` vs `result[0]`). NamedTuples also support default values, reducing boilerplate at call sites.

- For accumulating a summary or report across a loop, use a `@dataclass` with default field values rather than a plain dict or a NamedTuple constructed at the end. The dataclass makes the schema explicit and fields are directly mutable.

## Group into a `defaultdict`, not with `setdefault`

When a loop fills a dict of containers, make it a `collections.defaultdict` of that container and index
it, rather than calling `setdefault` on a plain dict. The container's type is stated once, where the dict
is made, and each write reads as plain indexing.

```py
# good:
label_onto_path_onto_size: dict[str, dict[str, int]] = defaultdict(dict)
for blob in blobs:
    label_onto_path_onto_size[label_of(blob)][blob.path] = blob.size

# bad:
label_onto_path_onto_size: dict[str, dict[str, int]] = {}
for blob in blobs:
    label_onto_path_onto_size.setdefault(label_of(blob), {})[blob.path] = blob.size
```

Give `defaultdict` its factory: `defaultdict()` with none raises `KeyError` on the first missing key, like
a plain dict.

## Imports

- ALWAYS `import typing as ty`. Use `ty.` prefix for typing constructs (e.g., `ty.NamedTuple`, `ty.Callable`).

- Do not add new imports for names already available through existing aliases.

## Return type annotations

All function definitions must include a return type annotation. For functions that return nothing, annotate with `-> None`.

## Mark module-level constants `ty.Final`

Annotate a module-level constant with `ty.Final`, including a private one. The type checker then refuses a
reassignment anywhere, and the reader knows at the definition that the name never changes. With a bare
`ty.Final`, the checker infers the literal type, so you don't need to spell the type out.

```py
# good:
_MEMBERSHIP_COL_NAME: ty.Final = "membership"

# bad:
_MEMBERSHIP_COL_NAME = "membership"
```

## Prefer Literal over bare str for constrained values

When a value is limited to a known set of strings, use `ty.Literal` (or a named alias of one) instead of `str`. This makes the constraint enforced by the type system rather than documented by a comment.

```py
# good:
DifferenceKind = ty.Literal["source_only", "dest_only", "diverged", "identical"]

class SyncAction(ty.NamedTuple):
    kind: DifferenceKind

# bad:
class SyncAction(ty.NamedTuple):
    kind: str  # "source_only" | "dest_only" | "diverged" | "identical"
```

## Write fields by name, never through attribute-name strings

Do not drive reads or writes of an object's fields from a list of attribute names (`getattr`/`setattr`
loops over a tuple of strings, tables mapping a type to field names). Spell out each access, even when
that means many similar lines. A name in a string is invisible to the type checker, to
rename-refactors, and to anyone grepping for who touches the field; an explicit assignment is not.

```py
# good:
record.start = shift(record.start)
record.end = shift(record.end)

# bad:
for name in ("start", "end"):
    setattr(record, name, shift(getattr(record, name)))
```

Bind the repeated transform once (e.g. a `partial`) so the lines stay short; the field names are the part
that must stay literal.

## Assign attributes on mutable attrs classes; don't `evolve` them

Don't use `attrs.evolve` on a mutable class (`@define` without `frozen`). Assign the attribute:
`stats.num_shards = ...`. `evolve` is for frozen classes, and even then only when nothing else works.
