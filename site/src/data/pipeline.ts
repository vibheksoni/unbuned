export interface Step {
  title: string;
  body: string;
}

export const pipelineIntro = {
  title: 'From executable to readable source.',
  lede: 'Every target goes through the same stages. Only the readers change, so the output looks the same whichever app you open.',
  note: 'Everything runs on the standard library. Lifting and Electron formatting use worker processes, set with -j.',
};

export const steps: Step[] = [
  {
    title: 'Identify the container',
    body: 'Windows PE, macOS Mach-O (thin or universal), Linux ELF or an asar archive. Each one has its own reader.',
  },
  {
    title: 'Find the payload',
    body: 'The .bun section of a Bun build, the .bundata section of an AOT build, or the file index of an asar archive.',
  },
  {
    title: 'Read the metadata',
    body: 'Bun module graph, AOT image tables or the asar file list say what is inside and where each file came from.',
  },
  {
    title: 'Split or lift',
    body: 'Bundles are cut into modules, AOT machine code is lifted function by function, and webpack or rspack chunks are split per module.',
  },
  {
    title: 'Name from evidence',
    body: 'Real paths come from the graph. Anything else is named only from what the code says about itself: a licence banner, a class name or a message id. Nothing is invented.',
  },
  {
    title: 'Format and report',
    body: '--format unpacks, deobfuscates and deminifies. Electron apps also get findings.md, listing prompts, feature flags and URLs with their file and line.',
  },
];
