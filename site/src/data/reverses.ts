export interface Target {
  tag: string;
  title: string;
  body: string;
  command: string;
  produces: string;
  color: string;
}

export const targets: Target[] = [
  {
    tag: 'Bun',
    title: 'Bun executables',
    body: 'Pulls the JavaScript bundle out of Windows PE, macOS Mach-O and Linux ELF builds. Modules keep the paths Bun recorded, original TypeScript comes back from source maps, and embedded files are named from the module graph.',
    command: 'python unbuned.py app.exe --all',
    produces: 'Bundle, modules, original sources and assets',
    color: 'oklch(0.84 0.13 82)',
  },
  {
    tag: 'Bun AOT',
    title: 'Bun AOT builds',
    body: 'Apps compiled with bun build --compile --aot ship machine code instead of a bundle. unbuned reads the BUNAOT01 image, decodes x86-64 and ARM64 code with its own decoders, and lifts every function back to JavaScript.',
    command: 'python unbuned.py app.exe --lift',
    produces: 'One JavaScript file per source module',
    color: 'oklch(0.82 0.11 200)',
  },
  {
    tag: 'Electron',
    title: 'Electron apps',
    body: 'Reads app.asar in pure Python, including app.asar.unpacked, and refuses any path that would leave the output folder. Webpack and rspack bundles are split into one formatted file per module, each named only from evidence in its own code.',
    command: 'python unbuned.py SomeApp/',
    produces: 'Modules, modules.json and findings.md',
    color: 'oklch(0.78 0.13 300)',
  },
  {
    tag: 'JavaScript',
    title: 'Obfuscated and minified code',
    body: 'A full ECMAScript parser and Prettier-style printer, written in Python. Packers, eval payloads, obfuscator.io string arrays and JSFuck are unpacked statically, and minified code is deminified back into statements, braces and plain literals.',
    command: 'python unbuned.py bundle.js',
    produces: 'Readable JavaScript. The formatter never runs the code it reads.',
    color: 'oklch(0.84 0.15 150)',
  },
];
