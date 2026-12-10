---
package: briefed
load-when:
  - command: '^lemonaid brief (attach|new)\b'
---
# Briefs

## Set your emoji as soon as you have a brief

When a brief is attached to you, whether you started with it or it was attached later, set your
inbox emoji before you go on with the work. Caleb uses the emoji to tell lemons apart in the inbox
and on tmux tabs.

- A reviewer, a lemon whose brief asks it to review another lemon's work, uses 🧐:
  `lemonaid inbox emoji --self 🧐`.
- Any other lemon picks an emoji that suits its work and that no live session holds
  (`lemonaid inbox emojis` lists the taken ones). Pick it yourself; don't ask Caleb.

lemonaid refuses an emoji that another live session holds, so a second reviewer running at the same
time can't take 🧐. Use 🔍 then, or 🔎 if that is taken too.
