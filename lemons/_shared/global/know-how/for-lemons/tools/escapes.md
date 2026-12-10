---
package: core
load-when:
  - command: '\\u[0-9A-Fa-f]{4}'
    section: Pass a string with a `\u` escape through a file, not a shell argument
    before: true
---
# Escape sequences

Getting a backslash escape to a program or into a file intact.

## Pass a string with a `\u` escape through a file, not a shell argument

A `﻿` written inside single quotes on a Bash tool command line reached the program as
the actual byte order mark character, so a search for the six characters `﻿` in a
source file matched nothing. Put such a string in a file or a quoted heredoc
(`<<'EOF'`) and have the program read it, then check the match count.

## Write escape sequences with a shell heredoc, not Claude Code's Write tool

Claude Code's Write tool turns `\uXXXX` escapes in the content it writes into the characters
themselves, so `"\u2028"` in Python source becomes a literal line separator and `` `\u003e` `` in a
doc becomes `` `>` ``. When a file must contain a backslash escape, write it with a quoted shell
heredoc (`cat > file <<'EOF'`), whose content reaches the file byte for byte, or build the character
in code (`chr(0x2028)`). Afterwards, check the file with `grep` for the escape you meant to write.
