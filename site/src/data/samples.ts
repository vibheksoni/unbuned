export type Mark = 'cline' | 'factory' | 'freebuff' | 'slate';

export interface Sample {
  id: string;
  name: string;
  vendor: string;
  mark: Mark;
  meta: string;
  note: string;
  href: string;
  archive?: { label: string; href: string };
}

const repo = 'https://github.com/vibheksoni/unbuned';
const readme = `${repo}/blob/master/README.md`;
const asset = (name: string) => `${repo}/releases/download/v1.1.0/${name}`;

export const samples: Sample[] = [
  {
    id: 'droid',
    name: 'Factory Droid',
    vendor: 'Factory',
    mark: 'factory',
    meta: 'droid.exe · 19.8 MB · 623 files · 4,914 sources',
    note: 'Agent logic, model settings and the app flows, plus 4,914 original source files from its source maps.',
    href: `${readme}#1-factory-droid-cli-droidexe`,
  },
  {
    id: 'freebuff',
    name: 'Freebuff',
    vendor: 'Freebuff',
    mark: 'freebuff',
    meta: 'freebuff.exe · 7.4 MB · 1 file · 1,241 sources',
    note: 'Minified down to a single module, and its source map puts all 1,241 original files back.',
    href: `${readme}#2-freebuff-desktop-freebuffexe-0090`,
  },
  {
    id: 'cline',
    name: 'Cline CLI',
    vendor: 'Cline',
    mark: 'cline',
    meta: 'cline.exe · 18.4 MB · 212 files',
    note: 'Unbundled, with every chunk named the way Bun recorded it and a shebang on the entry.',
    href: `${readme}#5-cline-cli-clineexe-3068`,
  },
  {
    id: 'slate',
    name: 'Slate',
    vendor: 'Random Labs',
    mark: 'slate',
    meta: 'slate.exe · 22.4 MB · 2 files',
    note: 'No public source anywhere, so reading it meant taking it apart. An OpenCode fork.',
    href: `${readme}#3-slate-slateexe-proprietary`,
    archive: { label: 'slate-full.7z', href: asset('slate-full.7z') },
  },
];
