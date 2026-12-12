# Paul Graham's essays, as a book

I've been reading Paul Graham's essays for years, mostly in a browser tab, mostly a few
paragraphs at a time between other things. I wanted them somewhere I could actually sit
down with: on my e-reader, on a long flight, in one place.

So I made this for myself. It gathers every essay from
[paulgraham.com](https://paulgraham.com/articles.html) into a single book, as an EPUB and
as a PDF, and it quietly rebuilds itself whenever he publishes something new. I'm leaving
it public in case it's useful to anyone else.

## Get the book

- [Download the EPUB](../../releases/latest/download/paul-graham-essays.epub) for a Kindle, Kobo, phone or tablet
- [Download the PDF](../../releases/latest/download/paul-graham-essays.pdf) for a laptop, or if you like the look of a printed page

Those two links always give you the newest edition. Older ones are on the
[Releases](../../releases) page.

## What's inside

All of the essays, each with its date and a link back to the original.

The first index groups them by theme, because that's how I tend to go looking for one:

- **Programming & Technology**: the early Lisp and hacker essays, and what came after
- **Startups**: ideas, cofounders, users, growth
- **Investors & Fundraising**: raising money and how investors think
- **Work & Life**: ambition, what to work on, school, kids
- **Ideas & Writing**: thinking clearly, writing well, unpopular opinions
- **Society & Economy**: wealth, inequality, cities, institutions

A second index lists everything by year, if you'd rather read it the way it was written.

His notes are linked both ways, so you can jump to one and come straight back to where
you were.

The themes are my own sorting, and some essays could sit in two or three of them. If you
think one is in the wrong place, tell me.

## A note on whose work this is

The essays are Paul Graham's, not mine. They're free to read on his site, and this is just
a more comfortable way for me to read them. It's unofficial and he has nothing to do with
it. If he, or anyone on his behalf, would prefer this didn't exist, open an issue and I'll
take the downloads down.

## If you want to tinker

The code that builds the book is all here and you're welcome to it (MIT licence). With
[uv](https://docs.astral.sh/uv/) installed:

```bash
uv sync
```

```bash
uv run pgbook build
```

You'll also need the Pango library (`brew install pango` on a Mac).
