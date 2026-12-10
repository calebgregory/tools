---
name: extract-principle
description: Distill a principle or a piece of work know-how from corrections made during this conversation, and add it to ~/tools/principles/, ~/tools/lemons/_shared/global/know-how/for-lemons/, or ~/tools/lemons/_shared/global/know-how/private.md.
disable-model-invocation: true
---

# Extract Principle

Analyze the current conversation to identify coding principles implied by the user's corrections to your output — either through direct edits, instructive feedback, or re-requests with different constraints.

## Steps

1. **Read existing rules** — read all `*.md` files under `~/tools/principles/` and `~/tools/lemons/_shared/global/know-how/`, to understand what's already documented and how it's structured
2. **Scan the conversation** for moments where the user corrected your output:
   - Direct instructions ("no, do it like X", "always use Y", "that's wrong because...", "why don't we do Z instead?")
   - Re-requests where the user rephrased with different constraints
   - Patterns where the user manually edited code you wrote (visible via file diffs or follow-up context)
   - Inline review comments the user left in files you changed
3. **Distill the principle** — generalize from the specific correction to the underlying _why_. The principle should be:
   - **Abstract**: not tied to the specific file/variable/function from the correction
   - **Actionable**: tells the agent what to do (or not do) in future situations
   - **Concise**: follows the density and tone of existing rules (see style guide below)
4. **Check for duplication** — grep existing rules for related concepts. If a related rule exists:
   - Propose **amending** the existing rule rather than adding a new one
   - Show the before/after of the amendment
5. **Classify** — a rule for writing code, tests or prose that holds anywhere goes in `~/tools/principles/` (public); how a lemon should work (its workflow, the user's setup) goes in `know-how/for-lemons/`, and a fact about a public tool or library goes in `know-how/for-lemons/tools/`, in the file for its kind of tool or one named for the tool (both public; list a new file in `index.md`); a fact about the monorepo's libraries, our infrastructure or work services goes in `know-how/private.md` (gitignored). If a correction is a general rule shown with a monorepo API, split it between the two. Then determine which existing file and section it belongs in, or whether it warrants a new file (explain why, propose a filename). A new file needs lemonaid doc-delivery frontmatter (`package` or `load-when`; copy a neighbor's), and a new `##` entry may deserve a trigger; run `~/tools/scripts/dev/lemonaid-docs/section-check` after
6. **Present the proposal** — show:
   - The correction(s) that motivated it
   - The proposed principle text
   - The target file and location (which section, or new section heading)
   - If amending: the diff of the existing rule
7. **Ask for confirmation** before writing anything
8. **Apply** — edit the target file on confirmation

## Style guide for principles

Match the voice and structure of the existing rules files:

- Start each principle with a `##` section heading that names the concept (imperative or noun-phrase)
- Follow with a short paragraph or bullet points explaining the principle
- Include a concrete example (code block with good/bad) only when the principle isn't obvious from prose alone
- Don't over-explain. Trust the reader to generalize.
- Don't restate what the heading already says in the first sentence.

## Rules

- Only extract principles that are **generalizable** — skip one-off preferences. A monorepo-wide convention is generalizable; it goes in `know-how/private.md`
- Never put work-internal names, hosts or IDs in `~/tools/principles/` or `know-how/for-lemons/`; both are public
- When in doubt about whether something is a principle vs. a one-off, ask the user
- Never write to rules files without explicit confirmation
- If the conversation contains multiple corrections, propose them one at a time
- If no corrections are found in the conversation, say so and exit — don't fabricate principles
