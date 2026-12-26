// Slides from Markdown: reads deck.md, one slide per "<!-- slide: id | kind -->" marker,
// renders each slide's Markdown with cmarker. Build: python build.py
#import "@preview/cmarker:0.1.6"

#let bg = rgb("#F6F4EF"); #let card = rgb("#FFFDF9"); #let line-c = rgb("#E2DED4")
#let ink = rgb("#18212F"); #let body-c = rgb("#3E4A5C"); #let muted = rgb("#5F6878")
#let navy = rgb("#14213D"); #let teal = rgb("#12707F"); #let teal-soft = rgb("#E3F0F1"); #let amber = rgb("#A4561A")
#let sans = ("Liberation Sans", "DejaVu Sans")
#let W = 960pt
#let H = 540pt

#let src-state = state("src", "")

#set document(title: "AI for TIA Portal: competitor analysis and business plan")
#set page(width: W, height: H, fill: bg, margin: (x: 50pt, top: 34pt, bottom: 44pt),
  footer: context {
    set text(size: 7.5pt, fill: muted)
    grid(columns: (1fr, auto), gutter: 16pt, src-state.get(), str(counter(page).get().first()))
  })
#set text(font: sans, size: 12.5pt, fill: body-c, lang: "en")
#set par(leading: 0.55em, spacing: 0.9em)
#show strong: set text(fill: ink)
#set list(indent: 4pt, spacing: 0.6em)
#show quote.where(block: true): it => block(fill: navy, radius: 6pt, inset: (x: 14pt, y: 9pt), width: 100%,
  text(fill: rgb("#F2EFE8"), size: 12pt, it.body))

// tables: a header-only table is a row of cards; any other table is a data table (navy header row)
#set table(stroke: none, inset: 0pt, gutter: 4pt)
#show table: set text(size: 9.5pt)
#show table.cell: c => {
  if c.y == 0 { block(fill: navy, radius: 3pt, inset: 5pt, width: 100%, text(fill: white, weight: "bold", c.body)) }
  else { block(fill: card, stroke: (bottom: 0.6pt + line-c), inset: 5pt, width: 100%, c.body) }
}
#show table: it => {
  let is-hdr(x) = x.func() == table.header
  let hdr = it.children.find(is-hdr)
  let cells = it.children.filter(x => not is-hdr(x))
  if hdr != none and cells.len() == 0 {
    let items = hdr.children.map(c => if c.has("body") { c.body } else { c })
    set text(size: 10.5pt)
    show "• ": [\ • ]
    grid(columns: (1fr,) * items.len(), gutter: 8pt,
      ..items.map(b => block(fill: card, stroke: 0.8pt + line-c, radius: 5pt, inset: 8pt, width: 100%, b)))
  } else { it }
}

#let md(s, iw: 100%) = cmarker.render(s, scope: (image: (path, alt: none) => image(path, alt: alt, width: iw)))

// scale content down until it fits the box
#let fit(body, w, h) = context {
  let f = 1.0
  for _ in range(5) {
    let m = measure(block(width: w / f, body)).height
    if m > 0pt { f = calc.min(1.0, h / m * f * 0.995) }
  }
  if f >= 0.999 { block(width: w, body) }
  else { scale(x: f * 100%, y: f * 100%, origin: top + left, reflow: true, block(width: w / f, body)) }
}

#let get(s, key) = { let m = s.match(regex("<!-- " + key + ": (.*?) -->")); if m == none { none } else { m.captures.first() } }

#let slide(part) = {
  let kind = if part.starts-with(regex("[^|]*\| title")) { "title" } else { "slide" }
  let kicker = get(part, "kicker"); let source = get(part, "source")
  let tm = part.match(regex("(?m)^#{1,2} (.*)$"))
  let title = if tm == none { "" } else { tm.captures.first() }
  let body = part.replace(regex("^[^\n]*-->"), "").replace(regex("<!-- (kicker|source|notes): .*?-->"), "")
  if tm != none { body = body.replace(tm.text, "") }
  body = body.trim()
  src-state.update(if source == none { "" } else { source })
  if kind == "title" {
    set page(fill: navy, footer: none)
    set text(fill: rgb("#C9CFDA"))
    v(1fr)
    if kicker != none { text(size: 11pt, fill: rgb("#F0A04B"), weight: "bold", tracking: 1pt, upper(kicker)) }
    v(6pt)
    text(size: 40pt, weight: "bold", fill: rgb("#F2EFE8"), md(title))
    v(14pt)
    text(size: 17pt, md(body))
    v(1.2fr)
    return
  }
  let header = {
    if kicker != none { text(size: 9.5pt, fill: amber, weight: "bold", tracking: 0.8pt, upper(kicker)); v(-4pt) }
    block(text(size: 23pt, weight: "bold", fill: ink, md(title)))
  }
  layout(size => {
    let hh = measure(block(width: size.width, header)).height
    header
    v(6pt)
    let avail-h = size.height - hh - 12pt
    let lines = body.split("\n")
    let i = lines.position(l => l.starts-with("!["))
    let rest = if i == none { body } else { lines.slice(0, i).join("\n") + "\n" + lines.slice(i + 1).join("\n") }
    if i != none and rest.trim().len() > 0 {
      let lw = size.width * 0.54
      let rw = size.width - lw - 16pt
      grid(columns: (lw, rw), gutter: 16pt,
        fit(md(lines.at(i), iw: lw), lw, avail-h),
        fit(md(rest, iw: rw), rw, avail-h))
    } else {
      fit(md(body, iw: size.width * 0.7), size.width, avail-h)
    }
  })
}

#let parts = read("deck.md").split("<!-- slide: ").slice(1)
#for (k, p) in parts.enumerate() {
  if k > 0 { pagebreak() }
  slide(p)
}
