export const electron = {
  title: 'Electron: an app.asar split into modules, with findings',
  lede: 'Point unbuned at an app folder, the folder of its executable or an app.asar. The archive is read in pure Python, every script is formatted, and the bundle is split into one file per module.',
  command: 'python unbuned.py SomeApp/resources/app.asar -o output/someapp',
  tree: `app.asar/
  .vite/build/main/
    _chunk.js
    modules.json
    modules/config-loader-2370.js
    modules/composer/attach-Kq9x.js
    modules/unnamed/5517.js
    vendor/lodash/8126.js
  findings.md
  findings.json`,
  findings: `# Findings: app.asar

## Prompts

- .vite/build/main/modules/composer/attach-Kq9x.js:14
  "You are a helpful assistant. Summarize the attached file in three bullets."

## Feature flags

- new-composer-layout  .vite/build/main/modules/composer/attach-Kq9x.js:88
- attachment-preview  .vite/build/main/_chunk.js:2041

## URLs

- api.example.com (2)
  https://api.example.com/v1/sessions  .vite/build/main/_chunk.js:412`,
  caption: 'Illustrative output for a made-up app. The names and strings are invented for this example.',
  notes: [
    'vendor/lodash/8126.js is named from the library banner that its own code carries.',
    'modules/composer/ is a feature folder, grouped by the translated message ids its modules use.',
    'modules/unnamed/5517.js keeps its numeric id, because nothing in its code names it.',
    'findings.md lists prompts, feature flags and URLs with their file and line. findings.json holds the full text.',
  ],
};
