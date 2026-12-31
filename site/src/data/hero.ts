import type { Line } from './types';

export const hero = {
  lede: 'unbuned is a single, dependency-free Python tool. Point it at a Bun executable, a Bun AOT build or an Electron app, and it writes readable, named JavaScript you can search, diff and audit.',
  command: 'pip install unbuned',
  note: 'Free, MIT licensed and on PyPI with no dependencies. Install it, then run unbuned app.exe.',
  facts: [
    { value: '0', label: 'Dependencies' },
    { value: '3.7+', label: 'Python version' },
    { value: '4', label: 'Kinds of app' },
    { value: '3', label: 'Operating systems' },
  ],
};

export const heroTerminal: Line[] = [
  { kind: 'cmd', text: 'unbuned droid.exe --all --format' },
  { kind: 'out', text: 'Modules: 623 files in output/droid/modules' },
  { kind: 'out', text: 'Assets: 80 files in output/droid/assets [decompressed]' },
  { kind: 'out', text: 'Asset names from module graph: 80 of 80' },
  { kind: 'out', text: 'Sources: 4914 files in output/droid/sources from 473 source maps' },
  { kind: 'out', text: 'Original source bytes: 42,608,826' },
];
