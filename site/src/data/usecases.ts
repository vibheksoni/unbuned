export interface UseCase {
  title: string;
  body: string;
}

export const usecases: UseCase[] = [
  {
    title: 'Looking inside an app',
    body: 'See how a shipped Bun, Electron or AOT app works without building a whole decompiler first.',
  },
  {
    title: 'Security research',
    body: 'Audit a released app for URLs, feature flags and calls it makes. Electron findings list each one with its file and line.',
  },
  {
    title: 'Malware analysis',
    body: 'Take apart a suspicious dropper or loader and see what it actually runs, from a Bun binary, an AOT build or an Electron shell.',
  },
  {
    title: 'Recovering lost code',
    body: 'The project is gone but the executable is still around. Get the logic back as readable JavaScript.',
  },
  {
    title: 'Reading minified code',
    body: 'Unpack obfuscator.io, packer and eval-style scripts, then read them as ordinary statements.',
  },
  {
    title: 'Challenges and CTFs',
    body: 'Get to the code fast when the clock is running.',
  },
];
