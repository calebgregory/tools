---
package: code
load-when:
  - edit: 'test_*.py'
  - create: 'test_*.py'
  - command: '^(emacs|nvim)\b.*(--batch|--headless)'
    section: Bound every headless test run, and leave none behind
    before: true
reminder: No test classes; three sections split by blank lines; the call under test visible in the test; check a fix's test fails without it.
---
# Testing

## Tests must be isolated

Unit tests should not share mutable state or depend on execution order. Each test must be independently runnable and independently meaningful.

## Tests must be self-contained

You should be able to understand what a test is testing by reading the test alone, without chasing down fixtures or shared context. Builder functions (that construct a valid object and accept override kwargs for the specifics under test) support this: they encapsulate how to build a valid instance while making the test-relevant values explicit at the call site.

Make builder parameters keyword-only (after `*`) with sensible defaults. This way call sites only specify the values relevant to the test, reducing visual clutter and focusing the reader on what matters.

## Parametrize what a test needs instead of binding to a module constant

Give the function a parameter with a production default, so production callers don't change:
`patients_dir_path: Path = _PATIENTS_DIR`. The test then passes `tmp_path` and needs no cleanup.

## Use `pytest.mark.parametrize` for simple mapping tests

When the test logic is identical across cases and only input/output differs, use `pytest.mark.parametrize` instead of writing separate test methods.

## No test classes

Do not use `class Test*` to group tests. Use modules for grouping instead.

## Group tests by module, then by function

Start with a single test file per source module (e.g., `test_foo.py` for `foo.py`). When a function under test needs more than one test, promote the test file into a directory and create a sub-module per function under test:

```
# before: single file
tests/test_foo.py

# after: directory named after the source module, with one test module per function
tests/foo/__init__.py
tests/foo/test_parse_value.py
tests/foo/test_validate_input.py
```

Pytest fixtures shared across test modules go in `conftest.py`. Plain helpers (builders, constants) shared across multiple test modules go in a `shared.py` sub-module. Only create `shared.py` when a helper is actually used by more than one module — if it's only used by one, keep it in that module.

This keeps things flat until there's a real reason to add structure, and the test tree remains a refinement of the source tree.

When converting an existing `test_foo.py` into a directory, `git mv test_foo.py foo/test_foo.py` first to preserve history. Then extract per-function test modules out of it. If the original file ends up empty, delete it.

## Don't wrap the function under test in a helper

The call to the function being tested should be visible in the test body, not hidden behind a helper. Helpers are fine for constructing test data (builders, fixture factories), but the act of calling the thing under test is part of what the reader needs to see to understand the test.

## Separate a test's three sections with whitespace

A unit test reads as three sections: (1) setup, (2) `result = func_under_test(inputs)`, (3) assertions. Use blank lines to segregate them.

- **Always** put a blank line between the call to the function under test (2) and the assertions (3). This is the non-negotiable one — the reader should be able to see at a glance where the act ends and verification begins.
- Put a blank line between setup (1) and the call (2) **when setup is its own statement**. If the inputs can be constructed succinctly inline in the call, setup and the call don't need separating — but the call still gets separated from the assertions.

```py
# good — three sections, each separated
def test_membership():
    small = key.Cohort(zip3="372", state="TN", year_of_birth=1985, gender="M")
    not_small = key.Cohort(zip3="376", state="TN", year_of_birth=1990, gender="F")

    parquet = _small_cohorts_parquet(dir_, [small])

    assert is_in_small_cohort(parquet, small) is True
    assert is_in_small_cohort(parquet, not_small) is False

# good — inputs constructed inline, so setup and act aren't separated; act still separated from assertions
def test_from_patient_summary():
    summary = builder(PatientSummary)(zip3="376", state="TN", gender="F", year_of_birth=1990)

    assert derive.from_patient_summary(summary) == key.Cohort(
        zip3="376", state="TN", year_of_birth=1990, gender="F"
    )
```

When a test inlines an input expression into the call _and_ into the assertion such that the three sections are illegible, prefer pulling the input into a named setup variable (e.g. `not_small`) so the sections read cleanly.

## Assert whole object equivalence

When the expected object is easily constructible, assert equality against a complete instance rather than checking fields one by one. This catches missing or unexpected fields and reads as a specification.

## Use `is None` for None checks on numeric types

`if x` treats 0 as falsy, which is wrong when 0 is a valid domain value (e.g. `Identifier(0)`). Always use `if x is None` when the variable can legitimately be zero.

## Check that a test fails without the fix it guards

A test written for a fix proves nothing until you have seen it fail without the fix. Undo the fix once
(comment it out, or swap the guard for a no-op), run the test, and see it fail; then restore the fix.
A test for a race or an ordering bug is the easy one to get wrong: the code under test often recovers
by some other path (a retry, a re-read), so the test passes whether or not the fix is there. If it
does pass without the fix, force the interleaving the bug needs, for instance by pausing one step until
the other side reaches its own.

Undo the fix by bringing back the old behavior, not just by deleting the fix's lines. Other code may
catch the case another way once a line is gone, and the test then passes for the wrong reason.

For example, a server refuses to edit an open buffer once the file on disk has changed since the
buffer opened. To tell, it records the file's contents at open (a baseline) and compares the file
with it before each edit. Before the fix, it recorded a baseline only when the buffer matched the
file, and a buffer with no baseline counted as unchanged, so a buffer opened with unsaved changes
never noticed the file changing. The test opens such a buffer, changes the file, and expects the
edit to be refused. Deleting the fix's line, the one that records a baseline at open, still passes
the test: the comparison now sees no baseline against an existing file and calls that a change.
Restoring the old rule as well, so that no baseline counts as unchanged, makes the test fail.

## Bound every headless test run, and leave none behind

Run every headless test run (`emacs --batch` with ERT, `nvim --headless`, a test server, a browser) under a timeout, so a test caught in an infinite loop ends the run with an error instead of spinning. Pick a limit a few times longer than a passing run takes. The timeout must kill the whole process group, not just the process you started: a launcher can be a wrapper that runs the real program as its child (mise's `emacs` is a `/bin/sh` script that runs Emacs.app), and killing the wrapper leaves the program running with no parent. GNU `timeout` (`gtimeout` on macOS without coreutils' unprefixed names) signals the group by default, unless given `--foreground`. Python's `subprocess.run(..., timeout=...)` kills only the direct child, so start the run with `start_new_session=True` and end it with `os.killpg` on timeout and on any early exit. A run started in the background is yours to end: before your turn ends, wait for it or kill it, then check with `ps` that none of your runs are left.

On 2026-12-10, six ERT runs for marj's Emacs client (then called pith) outlived the lemon's turn, were left with no parent, and each spun a core at 95% for four and a half hours until Caleb heard his fan. One test looped forever. The runs had timeouts, but each killed only mise's wrapper script, so Emacs went on spinning.

For nvim, also see "End a headless nvim script on every path" in [`lemons/marj-dev.md`](../lemons/marj-dev.md): a script that raises before its `qa!` waits for input forever.
