---
package: code
---
# argh

## Check a script's CLI through its own entry point

argh builds a different command line depending on how you call it. `argh.dispatch_command(f)`, which a
script's `if __name__ == "__main__"` usually calls, makes a keyword-only parameter without a default a
positional argument; `ArghParser().set_default_command(f)` makes the same parameter an option (`--name`).
Two reviewers on 2026-12-04 checked a particular command through the bare parser, concluded the
documented positional form would fail, and were wrong. To check how a script parses, run its own
`--help`, or call the same function the script calls with your argv; don't rebuild the parser another
way.
