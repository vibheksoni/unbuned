import type { Line } from './types';
import { readme } from './site';

export type Mark = 'amp' | 'cline' | 'factory' | 'freebuff' | 'slate';

export interface Sample {
  id: string;
  file: string;
  name: string;
  vendor: string;
  mark: Mark;
  meta: string;
  command: string;
  output: string[];
  note: string;
  href: string;
  snippet?: { title: string; before: string; after: string };
  archive?: { label: string; href: string };
}

const asset = (name: string) => `https://github.com/vibheksoni/unbuned/releases/download/v1.1.0/${name}`;

export const samples: Sample[] = [
  {
    id: 'droid',
    file: 'droid.exe',
    name: 'Factory Droid',
    vendor: 'Factory',
    mark: 'factory',
    meta: 'droid.exe, 275 MB, 623 modules, 4,914 sources',
    command: 'python unbuned.py droid.exe -o output/droid/full --all --format',
    output: [
      'Modules: 623 files in output/droid/full/modules',
      'Assets: 80 files in output/droid/full/assets [decompressed]',
      'Asset names from module graph: 80 of 80',
      'Sources: 4914 files in output/droid/full/sources from 473 source maps',
      'Original source bytes: 42,608,826',
    ],
    note: 'Agent logic, model settings and app flows. The source maps put back 4,914 original files, each under its real path.',
    href: `${readme}#1-factory-droid-cli-droidexe`,
  },
  {
    id: 'freebuff',
    file: 'freebuff.exe',
    name: 'Freebuff',
    vendor: 'Freebuff',
    mark: 'freebuff',
    meta: 'freebuff.exe, 142 MB, 1 module, 1,241 sources',
    command: 'python unbuned.py freebuff.exe -o output/freebuff/full --all --format',
    output: [
      'Modules: 1 files in output/freebuff/full/modules',
      'Assets: 22 files in output/freebuff/full/assets [decompressed]',
      'Sources: 1241 files in output/freebuff/full/sources from 1 source maps',
      'Original source bytes: 13,456,751',
    ],
    note: 'Pre-bundled and minified into one 7.4 MB module. The source map puts 1,241 original files back in their real layout, under src/, common/ and packages/.',
    href: `${readme}#2-freebuff-desktop-freebuffexe-0090`,
  },
  {
    id: 'slate',
    file: 'slate.exe',
    name: 'Slate',
    vendor: 'Random Labs',
    mark: 'slate',
    meta: 'slate.exe, 22.4 MB of JavaScript, 2 modules, 16 files',
    command: 'python unbuned.py slate.exe -o output/slate/full --all --format',
    output: [
      'JavaScript: 22.4 MB, formatted',
      'Modules: 2, both ES modules',
      'Embedded files: 16, all named from the module graph',
    ],
    note: 'Proprietary, with no public source anywhere. Extracting the bundle was the only way to read the code, and it is an OpenCode fork.',
    href: `${readme}#3-slate-slateexe-proprietary`,
    archive: { label: 'slate-full.7z', href: asset('slate-full.7z') },
  },
  {
    id: 'amp',
    file: 'amp.exe',
    name: 'Amp CLI',
    vendor: 'Amp',
    mark: 'amp',
    meta: 'amp.exe, 103.9 MB, 2 modules, 1 asset',
    command: 'python unbuned.py amp.exe -o output/amp/full --all --format',
    output: [
      'JavaScript: 13.2 MB, formatted, UTF-8',
      'Modules: 2',
      'Entry point: B:/~BUN/root/amp-windows-x64.exe',
      'Asset: 0000-keyring.win32-x64-msvc-108knn1q.node, 427,520 bytes',
    ],
    note: 'The bundle is UTF-16 inside the binary. unbuned decodes it to plain UTF-8 JavaScript, and node --check parses the result.',
    href: `${readme}#4-amp-cli-ampexe-001790956876`,
  },
  {
    id: 'cline',
    file: 'cline.exe',
    name: 'Cline CLI',
    vendor: 'Cline',
    mark: 'cline',
    meta: 'cline.exe, 111.9 MB, 212 modules, 13 assets',
    command: 'python unbuned.py cline.exe -o output/cline/full --all --format',
    output: [
      'Modules: 212',
      'js length: 18386663',
      'rebuilt length: 18386663',
      'identical: True',
    ],
    note: 'Unbundled, with 212 ES modules that reassemble byte for byte into the original JavaScript. The extracted CLI prints the same output as the original for every read-only command tried.',
    href: `${readme}#5-cline-cli-clineexe-3068`,
    snippet: {
      title: 'Embedded payloads stay byte exact',
      before: '"; Query from: https: //raw.githubusercontent.com/tree-sitter/..."',
      after: '"; Query from: https://raw.githubusercontent.com/tree-sitter/..."',
    },
  },
];
