---
package: core
load-when:
  - edit: '*.md'
  - command: '^gh pr (create|edit)\b'
reminder: Reader-facing prose — lead with the point, active voice with the actor named, no contrastive pairs or setup/payoff openers.
---
# writing style

Generally speaking, __respond in “Simple Technical English”, the ASD-STE100 standard.__

## Writing in my voice

I generally have a casual writing style; I type how I speak.  The most important thing is communicating clearly.  Lead with the most important detail.  Write fluidly in complete sentences; don't write in sentence fragments for the sake of brevity.  If communicating about a logical sequence or rationale, lead with the conclusion, then present the logical argument's sequence naturally.  Always pay attention to how confident you are in your claims.  As you write, consider whether you might be wrong.  If you have doubts, ask questions or research an answer.  If you can't find one, say so - "I'm not totally sure about this, but I _think_ ..."

## Reader-facing prose

This governs text other people will read: documentation, ADRs, notes, Obsidian explainers, commit bodies, PR descriptions, and Slack posts. It does not govern chat replies (the output style handles those).

### Register

Address technically literate adults. Present the problem, the decision, and the reasoning. Plain language does not mean dumbed-down language; be precise and technical when the subject calls for it, but use plain terms for plain ideas. Don't aim for clever, pithy, or memorable phrasing. The goal is transparent communication, not prose craft. Write for the subject, not for effect: no editorializing, inflating stakes, corporate filler ("learnings", "synergies"), or resume verbs ("championed", "drove alignment").

### Structure

Lead with what the reader needs. Conclusions first, then supporting detail. Do not open with background when the reader expects a decision. No introductory framing ("In this document we will explore...", "This section covers..."). Start with the substance.

When writing a summary at the end of a work session (for a daily note, handoff, or status update), introduce every reference from scratch. Name items and describe their function in full sentences before drawing conclusions. The reader lacks the context of the intermediate work.

### Voice

Write in the active voice with the agent named. Describe transforms, redactions, migrations, and any other decided behavior as something we do: "We drop the whole `Occurrence` row", not "the row drops"; "We apply the same value set on all three sources", not "the same value set applies". Reflexive and passive phrasing — "the code nulls", "the null applies", "X is dropped" — hides who decided, and reads as though the system behaves that way of its own accord. Someone chose this, and a reader reviewing the choice needs to see that. Reserve the passive for the rare case where the actor genuinely doesn't matter or isn't known.

Name the actor for other parties too, not just us: "the spec marks the field No Change", "the vendor delivers the value zero-padded", "their 7/24 answer confirms the per-type dispatch".

This applies to headings and bold labels as well as sentences. "We null implausible values instead of transforming them", not "Implausible values null instead of transforming".

### Pointing at code

Link to the code, don't spell the path out in prose. A trailing `— [code](./rules/exclude_disallowed.py)` on an entry is better than the same path in backticks: the reader can click it, and the link checker catches it when the file moves. When an entry has more than one site, give each link a name that says what it is (`— [user authn](...), [authz middleware](...)`) rather than repeating "code". When the path falls mid-sentence, link it in place.

### Anti-patterns

These are common in Claude output and must be avoided:

- __Contrastive pairs.__ Stating the same point forward then inverted for emphasis ("A failed file is a known gap. A file parsed with guessed values is a silent one."). Say it once, forward.
- __Setup/payoff openers.__ A label followed by a colon and the actual content ("Writes are straightforward:", "The key insight:"). Just state the content.
- __Formulaic labels.__ "The property that matters:", "The important property:". Just state the property.
- __Redundant restatement.__ A second sentence that restates the first one more cleverly. Cut the second.
- __Literary framing.__ "if you squint", "turned out to be an argument about where that line sits." State the fact directly.
- __Dense vocabulary nobody uses in conversation.__ "not decipherable" when you mean "not clear", "philosophy" when you mean "approach."
- __Prefatory hedging.__ "Worth noting", "Interestingly", "Importantly." If it's worth noting, note it without the preamble.
- __Buried lede in sentences.__ Putting the most important idea at the end of the sentence, forcing the reader to finish and re-parse. Lead with the point, then qualify.
- __Claude tells.__ Phrases that mark text as AI-generated: "the recording half", "the decision leans on", "which is the single reason" packed into a relative clause (break it out as its own sentence). Using "land" as a verb for anything that isn't flying. Using "load-bearing" (describe the role concretely instead).
- __Unnecessary defense.__ Sometimes when you write, you include technical details as if you are anticipating criticism from your reader - e.g., "I used the standard samples (memoized, no recompute)". You don't need to do that. Where I work, "memoized" is a very important distinction, but for the most part it goes without saying. It becomes distracting when you include details like that. The reader will know it's memoized; you don't need to tell them. If its importance is so great it needs to be mentioned, give it its own sentence and explain why it's important.

### If a picture can convey the information, draw it

When the information is a structure or a process (how files are laid out, how one thing becomes
another, what a transform does to a sequence), an ASCII diagram in the docstring or doc is often clearer
than prose, and shorter. Draw it and let it speak for itself; put a sentence or two around it for what
the picture cannot show, and stop. Do not describe the picture in words as well.

A sign that a diagram is due: the prose introduces a new noun ("piece", "chunk") to carry a shape the
reader has to reconstruct in their head.

```py
"""Compaction takes each membership's shards in sub-partition order, row group by row group, and starts
a new file wherever the next row group would take the file past the target. Digits are the shard a row
group came from:

    shards   [0 0 0 0 0 0 0] [1 1 1 1 1 1 1] [2 2 2 2 2 2 2] [3 3 3 3 3 3 3] ...
    files    [0 0 0 0 0 0 0 1 1 1] [1 1 1 1 2 2 2 2 2 2] [2 3 3 3 3 3 3 3 ...
"""
```

## Use the precise term, even when it is longer

In a specialized context, name the thing you mean with its full domain term, not with the generic word inside it. "Config", "label", "source", "policy" and "key" each mean several things in a large system, and the reader has to work out which one you meant; the precise term ("retry policy", "partition key", the field's own name) says it outright. This holds for prose, for identifiers, and for the names of functions and variables. Prefer the longer, exact term whenever that is what is intended. Shortening it is a common habit of generated text, and it reads as vague to anyone who knows the domain.

## Round numbers to the precision the reader needs

In a report for readers who didn't do the work, round large counts and dollar amounts to what the reader needs to act on: 7.3M patients, about $8,900. Keep a number exact only when its exact value is the point: zero differences, a small count of exceptions, or a ratio such as 45 of 1,017. Exact figures belong in the working documents the report links to.

## Write each paragraph on one line in a document written for me to read

In a scratch or temporary document written for me to read, such as a reading order or a review aid, write each paragraph and each bullet on a single line, and let my viewer wrap it. Text hard-wrapped at a fixed width looks mangled when the viewer wraps it again at a different width. This doesn't apply to files in a repository whose formatter wraps Markdown at a fixed width; follow that repository's convention there.
