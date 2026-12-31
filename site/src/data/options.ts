export interface Flag {
  flag: string;
  scope: string;
  effect: string;
}

export interface FlagGroup {
  title: string;
  flags: Flag[];
}

export const setup = `git clone https://github.com/vibheksoni/unbuned.git
cd unbuned
python unbuned.py app.exe --inspect
python unbuned.py app.exe --all --format`;

export const setupNote =
  'Run --inspect first to see what is inside a file without writing anything. Output goes to output/<name>/, and the JavaScript lands in output/<name>/<name>.js.';

export const groups: FlagGroup[] = [
  {
    title: 'Output',
    flags: [
      { flag: '-o, --output DIR', scope: 'All', effect: 'Write to DIR instead of output/<name>' },
      { flag: '-a, --all', scope: 'Bun', effect: 'Modules, sources, assets, manifests and bytecode in one pass' },
      { flag: '-m, --modules', scope: 'Bun', effect: 'One file per compiled module, plus manifest.json' },
      { flag: '--sources', scope: 'Bun', effect: 'Original sources recovered from the source maps' },
      { flag: '--assets', scope: 'Bun', effect: 'Non-JavaScript files the executable embeds' },
      { flag: '--bytecode', scope: 'Bun', effect: 'The JavaScriptCore bytecode regions around the JavaScript' },
      { flag: '--skip-existing', scope: 'All', effect: 'Never overwrite an existing output file' },
      { flag: '-q, --quiet', scope: 'All', effect: 'Suppress progress output' },
    ],
  },
  {
    title: 'Formatting',
    flags: [
      { flag: '--format', scope: 'Bun', effect: 'Format, deobfuscate and deminify the JavaScript. Electron scripts are always formatted.' },
      { flag: '--indent N', scope: 'Bun', effect: 'Spaces per indentation level with --format (default 2)' },
      { flag: '--wrap-at N', scope: 'Bun', effect: 'Column where --format wraps long lines (default 100, 0 disables)' },
    ],
  },
  {
    title: 'Inspection',
    flags: [
      { flag: '--inspect', scope: 'All', effect: 'Report on the file without writing anything' },
      { flag: '--json', scope: 'All', effect: 'Emit the inspection report as JSON' },
      { flag: '--arch CPU', scope: 'Bun', effect: 'Pick a slice from a universal Mach-O by CPU type' },
      { flag: '--chunk-size N', scope: 'Bun', effect: 'Boundary scan granularity (default 1000)' },
      { flag: '--threshold F', scope: 'Bun', effect: 'Non-text ratio that ends the JavaScript (default 0.3)' },
    ],
  },
  {
    title: 'AOT lifting',
    flags: [
      { flag: '--lift', scope: 'AOT', effect: 'Lift the compiled functions back to JavaScript' },
      { flag: '--lift-first N', scope: 'AOT', effect: 'First unit to lift (default 0)' },
      { flag: '--lift-count N', scope: 'AOT', effect: 'Number of units to lift, for a quick sample (default all)' },
      { flag: '-j, --jobs N', scope: 'AOT, Electron', effect: 'Worker processes: one per CPU for lifting, up to four for Electron formatting' },
    ],
  },
  {
    title: 'Electron',
    flags: [
      { flag: '--include PATTERN', scope: 'Electron', effect: 'Write only the archive paths that match a glob or substring. Repeatable.' },
    ],
  },
];
