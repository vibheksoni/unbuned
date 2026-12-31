export interface Faq {
  question: string;
  answer: string;
}

export const faqs: Faq[] = [
  {
    question: 'What does unbuned reverse?',
    answer:
      'Four kinds of JavaScript app. Bun executables on Windows, macOS and Linux give back their JavaScript bundle, modules and original sources. Bun AOT builds, which ship machine code, are lifted back to JavaScript. Electron apps are unpacked from app.asar and split into modules. Obfuscated and minified code is unpacked and deminified by the built-in formatter.',
  },
  {
    question: 'Do I need to install anything?',
    answer:
      'Only unbuned itself: pip install unbuned. It has no dependencies and uses only the standard library, on Python 3.7 or newer. From a clone, python -m unbuned works without installing. The one optional extra is unbuned[zstd], which unpacks the Zstandard-compressed assets some bundles embed. Without it those files are kept compressed.',
  },
  {
    question: 'Does it run the app or the code?',
    answer:
      'No. Bun and Electron extraction read the file, AOT lifting decodes machine code, and the deobfuscator never runs the code it reads.',
  },
  {
    question: 'Which Bun AOT builds does it support?',
    answer:
      'Bun AOT images in formats 6 and 8, written by Bun 1.4 and 1.5, on x86-64 and ARM64, for Windows, macOS and Linux (glibc and musl). Format 8 has been checked on x86-64 builds only, because Bun cannot cross-compile AOT images.',
  },
  {
    question: 'How long does lifting take?',
    answer:
      'Minutes on a large program. A program with 326,579 compiled functions lifts with 0 failures. Use --lift-count to lift a sample first, and -j to choose the number of workers, since each worker holds its own copy of the image tables.',
  },
  {
    question: 'Can it get the original source files back?',
    answer:
      'When the app shipped source maps, yes. unbuned unpacks them and writes the original files into a folder that keeps their real paths. Factory Droid and Freebuff both ship source maps, so thousands of files come back.',
  },
  {
    question: 'How does it name things?',
    answer:
      'Bun bundles get the real paths Bun recorded in its module graph. Electron modules are named only from evidence in their own code, such as a licence banner, a class name or message ids, and keep their numeric id otherwise. Lifted functions without a recorded name are called f followed by their FunctionID. Nothing is invented.',
  },
  {
    question: 'Is lifted code something I can run?',
    answer:
      'No. It is a reading aid that shows the logic in JavaScript. It is not source you can rebuild or run unchanged.',
  },
  {
    question: 'Am I allowed to use it?',
    answer:
      'It is meant for reverse engineering, security research, malware analysis, learning and recovering your own code. Respect the licence of the software you look at, any contract you agreed to, and the law where you live. Extracted or lifted code still belongs to whoever wrote the program.',
  },
];
