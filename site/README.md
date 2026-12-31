# unbuned site

The one page site for unbuned. Astro, static output, no UI or runtime
dependencies, no external fonts, scripts, trackers or CDNs.

## Run it

```bash
cd site
npm install
npm run dev
```

## Build it

```bash
npm run build
npm run preview
```

The build writes `dist/`: one HTML page, one stylesheet (inlined when small),
and the files in `public/`.

## Layout

| Path | What it is |
|---|---|
| `src/layouts/Base.astro` | Document head, SEO meta, Open Graph, JSON-LD |
| `src/styles/global.css` | Design tokens, base styles, code token colours, exhibit layout |
| `src/pages/index.astro` | Section order only |
| `src/components/` | One component per section, plus shared pieces: `CodePanel`, `Terminal`, `CopyCommand`, `SectionHead`, `Mark` |
| `src/data/` | Every string on the page: `site`, `hero`, `reverses`, `pipeline`, `samples`, `lift`, `electron`, `deobfuscate`, `options`, `limits`, `usecases`, `faq`, `footer` |
| `src/helpers/highlight.ts` | Small tokenizer that colours JavaScript, shell, Markdown and tree output with `t-*` spans |
| `src/helpers/text.ts` | HTML escaping, and keeping command-line flags on one line in body copy |
| `public/` | Favicons, `logo.png`, `og.png`, `robots.txt`, `sitemap.xml`, `llms.txt`, `llms-full.txt`, `ai.txt`, `.well-known/llms.txt` |

The sections, top to bottom: hero with the copyable `python unbuned.py app.exe`
command, four kinds of app, how it works, live examples (real Bun apps, the
AOT lift, Electron output, deobfuscation before and after), every flag
grouped by purpose, limits, use cases, FAQ and a footer.

## Changing the copy

Edit the files in `src/data/`. The examples are real tool output. Refresh
them from a real run when the tool's output format changes, and keep the
Electron tree and findings excerpt labelled as illustrative. The deobfuscation
pairs were produced with `jsformat.format_js` from the repository; rerun it on
the `before` text to check the `after` text if either changes.

Do not add comments to the code, and do not add emoji or non-ASCII
decoration to the page copy.

## Refreshing the social card

`public/og.png` is 1200 by 630. It was rendered from a small HTML file with
headless Chrome, using the same logo and tagline as the page. Re-render it
after changing the tagline or the command shown on it.

## Verifying a change

```bash
npm run build
```

Then serve `dist/` with `npm run preview` and capture full-page screenshots at
1440 and 390 pixels wide. The build has no Astro warnings. The npm warning
about `build-from-source` comes from a user environment variable, not from the
site.

## Changing the domain

`astro.config.mjs` sets `site` and `base`. They are currently
`https://vibheksoni.com` and `/unbuned`.

That is deliberate. The `vibheksoni.com` GitHub Pages site already owns the
domain, so GitHub serves every project repository as a path underneath it and
redirects `vibheksoni.github.io/unbuned/` to `vibheksoni.com/unbuned/`. The
canonical, Open Graph and sitemap URLs all point at the branded address so
search engines are not sent through a redirect.

To move to a root domain of its own, such as `https://unbuned.example`, set a
CNAME for the Pages site and change both values:

```js
const site = 'https://unbuned.example';
const base = '/';
```

Then update the absolute URLs that are written by hand rather than generated:
`public/robots.txt`, `public/sitemap.xml`, `public/llms.txt`,
`public/llms-full.txt`, `public/ai.txt` and `public/.well-known/llms.txt`.

## Deploying

`.github/workflows/pages.yml` builds `site/` with Node 22 and publishes
`dist/` to GitHub Pages on pushes to `master` that touch `site/` or the
workflow. Enable Pages for the repository with source set to GitHub Actions.
