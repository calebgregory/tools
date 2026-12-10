---
package: [pith-dev, obsidian-dev]
load-when:
  - edit: '*obsidian*/**/*.ts'
  - create: '*obsidian*/**/*.ts'
---
# Obsidian

## Read a note's text from its file until its editor is known to hold it

A plugin that follows notes through Obsidian's editor (a CodeMirror update listener, or `editorInfoField`
with the editor's document) can read one note's text under another note's name. While a tab switches
notes, its editor state names the new note before it holds the new text, and `file-open` fires in that
gap. In reading view the gap lasts: the editor keeps the old note's text until the tab returns to live
preview or source mode, and it doesn't take in changes to the file on disk either, so no editor update
reports them. A plugin that sent a note's first text from the editor showed one note's comment threads
on another, and missed a reply written to disk while the note was in reading view.

So take a note's first text from its file (`vault.read`), and while every tab shows it in reading view,
follow the file (`vault.on("modify")`) rather than the editor. After that, an editor update that starts
from the text you already have is safe to follow: it can only be an edit to that note.

## Obsidian turns text selection off in its interface

Obsidian sets `user-select: none` across its interface, so text a plugin renders in a sidebar or panel
can't be selected unless the plugin's CSS sets `user-select: text` on it. Rendering it with
`MarkdownRenderer.render` doesn't change that. A feature that reads the reader's selection there sees
none until the CSS allows it.

## Links in Markdown a plugin renders don't open by themselves

`MarkdownRenderer.render` into a plugin's own view draws `a.internal-link` elements, but nothing opens
them on click there; the reading view handles links for its own content only. Handle the click yourself
(`workspace.openLinkText(target, sourcePath, newTab)`, with the target from `data-href`), and leave
external links alone so Obsidian's own handler still gets them.
