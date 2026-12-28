# Slides from Markdown with Typst

`deck.md` is the source of the slide deck: one slide per `<!-- slide: id | kind -->` marker. Speaker notes, kickers and source lines go in HTML comments. Typst renders it with the [cmarker](https://typst.app/universe/package/cmarker) package.

## Build

```sh
pip install typst            # the Typst compiler as a Python package
python build.py ../docs/slides
```

To build only the PDF: `typst compile deck.typ deck.pdf` (Typst CLI), or `python -c "import typst; typst.compile('deck.typ', output='deck.pdf')"`.

- **Fonts:** Liberation Sans, falling back to DejaVu Sans.
- **Packages:** `@preview/cmarker:0.1.6`, downloaded by Typst on the first build.
- **Vendor screenshots** are not redistributed. Those slides show a caption in their place.

## Files

| File | What it is |
|---|---|
| `deck.md` | Slide content in Markdown. Edit this file |
| `deck.typ` | Typst template: splits `deck.md` into slides, styles tables and cards, places an image beside the text, and scales down a slide that would overflow |
| `img/`, `svg/` | Simulator screenshots, survey charts and diagrams used by the slides |
| `build.py` | Builds `deck.pdf`, one SVG per slide and an HTML viewer (arrow keys, N for notes, G for overview) |
| `html2md.py` | One-off converter that produced the first `deck.md` from the claude.ai slide HTML in `../deck/`. Not needed for normal edits |
