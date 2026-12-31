import type { Line } from './types';

export const hero = {
  eyebrow: 'One tool, four kinds of JavaScript app',
  lede: 'unbuned is a single, dependency-free Python tool. Point it at a Bun executable, a Bun AOT build or an Electron app, and it writes readable, named JavaScript you can search, diff and audit.',
  command: 'python unbuned.py app.exe',
  targets: ['Bun executables', 'Bun AOT builds', 'Electron apps', 'Obfuscated JS'],
  facts: [
    { value: '0', label: 'Third-party packages' },
    { value: '3.7+', label: 'Python version' },
    { value: '4', label: 'Kinds of app' },
    { value: '3', label: 'Operating systems' },
  ],
};

export const heroTerminal: Line[] = [
  { kind: 'cmd', text: 'python unbuned.py droid.exe --all --format' },
  { kind: 'out', text: 'Modules: 623 files in output/droid/modules' },
  { kind: 'out', text: 'Assets: 80 files in output/droid/assets [decompressed]' },
  { kind: 'out', text: 'Asset names from module graph: 80 of 80' },
  { kind: 'out', text: 'Sources: 4914 files in output/droid/sources from 473 source maps' },
  { kind: 'out', text: 'Original source bytes: 42,608,826' },
];
