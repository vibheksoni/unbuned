<div align="center">

<img src="https://raw.githubusercontent.com/vibheksoni/unbuned/master/assets/unbuned.png" alt="unbuned logo" width="200"/>

# unbuned

**Reverse JavaScript apps: Bun executables, Bun AOT native images, Electron apps, and minified or obfuscated JavaScript**

One zero-dependency Python tool for reverse engineering, malware analysis, security research, and code recovery. Point it at a Bun-compiled executable, a `bun build --compile --aot` executable that ships machine code instead of JavaScript, an Electron app or its `app.asar` archive, or a minified bundle, and it hands back readable, organized JavaScript.

[![Python](https://img.shields.io/badge/Python-3.7+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](https://github.com/vibheksoni/unbuned/blob/master/LICENSE)
[![PyPI](https://img.shields.io/pypi/v/unbuned.svg)](https://pypi.org/project/unbuned/)
[![Release](https://img.shields.io/github/v/release/vibheksoni/unbuned)](https://github.com/vibheksoni/unbuned/releases)
[![Platforms](https://img.shields.io/badge/Platforms-Windows%20PE%20%7C%20macOS%20Mach--O%20%7C%20Linux%20ELF-lightgrey.svg)](https://github.com/vibheksoni/unbuned)
[![Dependencies](https://img.shields.io/badge/Dependencies-None-success.svg)](https://www.python.org/downloads/)
[![Stars](https://img.shields.io/github/stars/vibheksoni/unbuned?style=social)](https://github.com/vibheksoni/unbuned/stargazers)
[![Forks](https://img.shields.io/github/forks/vibheksoni/unbuned?style=social)](https://github.com/vibheksoni/unbuned/forks)

[What It Reverses](#what-it-reverses) | [Why It Exists](#why-it-exists) | [Quick Start](#quick-start) | [Features](#features) | [AOT Executables](#aot-executables) | [Electron Apps](#electron-apps) | [Formatting](#formatting-the-output) | [Real-World Samples](#real-world-samples) | [How It Works](#how-it-works)

</div>

---

## What is unbuned?

**unbuned** is a zero-dependency Python reverse-engineering tool for JavaScript applications. One command takes an app as it was shipped and gives back the JavaScript inside it, organized and readable. It handles four kinds of target:

- **Bun executables** (`bun build --compile`): it locates the embedded bundle, strips the binary noise around it, and writes clean JavaScript back to disk, optionally split into modules under the names the binary records.
- **Bun AOT native images** (`bun build --compile --aot`): these carry no JavaScript at all, only machine code. `unbuned` reads the AOT image, decodes the x86-64 or ARM64 code with its own decoders, and lifts every compiled function back to readable JavaScript, grouped into the source modules it came from. See [AOT Executables](#aot-executables).
- **Electron apps**: an app folder, the folder of its executable, or an `app.asar` archive. `unbuned` unpacks the archive, splits webpack and rspack bundles into one file per module, and reports the prompts, feature flags and URLs the code holds. See [Electron Apps](#electron-apps).
- **Minified and obfuscated JavaScript**: wherever it turns up in the targets above, a built-in parser and printer lay it out again, a static deobfuscator undoes packers, encoders and string-array obfuscation without running the code, and a deminifier rewrites minifier idioms back into plain JavaScript. See [Formatting The Output](#formatting-the-output).

If you want to reverse engineer a Bun CLI, inspect a suspicious packed binary, audit an Electron app, recover lost app logic, or study how a production JavaScript app is bundled, this is the tool.

## What It Reverses

| Target                            | What you get                                                        | Command                              |
| --------------------------------- | ------------------------------------------------------------------- | ------------------------------------ |
| Bun executable                    | The bundled JavaScript, split into named modules                    | `unbuned app.exe -m`       |
| Bun AOT executable                | Image tables, and JavaScript lifted from the machine code           | `unbuned app.exe --lift`   |
| Electron app folder or `app.asar` | A readable tree of every script, one file per module, plus findings | `unbuned "<app folder>"`   |
| Minified or obfuscated code       | Formatted, deobfuscated and deminified JavaScript                   | `unbuned bundle.js`        |
| JavaScript inside a Bun executable | The same, applied to the extracted bundle                          | `unbuned app.exe --format` |

## Why It Exists

I built `unbuned` for the exact moment where an app lands on disk and you do not want a full reverse-engineering project just to see the application logic. Most of the time, the thing you actually need is the JavaScript, fast, with as little friction as possible. Bun executables, Bun AOT images, Electron apps and minified bundles each keep their JavaScript in a different shape, and each used to need its own tooling. This repo puts them behind one command.

That is the whole point of this repo: plain Python, no dependencies, no install ceremony, and output you can immediately grep, diff, format, or audit.

If this tool saves you time, star the repo. That is what helps it reach more reversers, researchers, and malware analysts.

---

## Installation

```bash
pip install unbuned
```

That puts an `unbuned` command on your path. It has no dependencies, needs only Python 3.7 or higher, and does not need Node.js, npm or Bun.

To unpack the Zstandard-compressed files some Bun bundles embed, install the optional extra:

```bash
pip install "unbuned[zstd]"
```

To run it from a clone instead, without installing anything:

```bash
git clone https://github.com/vibheksoni/unbuned.git
cd unbuned
python -m unbuned <path>
```

`python -m unbuned` takes the same arguments as the `unbuned` command everywhere below.

---

## Quick Start

Every target uses the same command. Pass it a Bun executable, a Bun AOT executable, an Electron app folder, an `app.asar` archive, or a JavaScript file:

```bash
unbuned <path>
```

### Bun Executable

```bash
unbuned droid.exe
unbuned amp.exe
unbuned cline.exe
```

Output lands here:

```text
output/<executable-name>/<executable-name>.js
```

### Bun AOT Executable

An executable built with `--compile --aot` has no JavaScript to extract, so add `--lift`. Start with `--inspect`, which reads the image tables without writing anything, then lift a small sample before committing to a full run:

```bash
unbuned app.exe --inspect
unbuned app.exe --lift --lift-first 0 --lift-count 2000
unbuned app.exe --lift
```

The lifted functions land in `output/<executable-name>/functions/`, one file per source module.

### Electron App

Point it at the app folder, the folder that holds its executable, or the `.asar` archive itself:

```bash
unbuned "<app folder>"
unbuned "<app folder>/resources/app.asar" -o output/app
unbuned "<app folder>" --include ".vite/build/*.js"
```

Each archive is written to `output/<name>/app.asar/`, where `<name>` is the app folder or the archive's file stem. Every script is formatted, the bundles are split into modules, and `findings.md` sits beside them.

### Minified Or Obfuscated JavaScript

Pass a `.js`, `.mjs` or `.cjs` file and it is unpacked, deobfuscated, deminified and printed for reading. Nothing in it is run:

```bash
unbuned bundle.js
unbuned packed.js -o output/packed --indent 4
```

The result is written to `output/<file-stem>/<file-name>`.

### Formatting A Bun Executable

`--format` reformats the JavaScript of a Bun executable: it deobfuscates and deminifies the code, then prints it for reading. Electron scripts are always formatted, and `--indent` and `--wrap-at` apply to them too.

```bash
unbuned droid.exe --format
unbuned droid.exe --format --indent 4 --wrap-at 120
unbuned droid.exe --all --format
```

### Options

| Flag                 | Effect                                                                                                   |
| -------------------- | -------------------------------------------------------------------------------------------------------- |
| `-o`, `--output DIR` | Write to `DIR` instead of `output/<name>`                                                                |
| `--format`           | Parse, deobfuscate, deminify and reformat the extracted JavaScript for reading                           |
| `--indent N`         | Spaces per indentation level when formatting (default 2)                                                 |
| `--wrap-at N`        | Column at which formatting wraps long lines (default 100, 0 disables)                                    |
| `-a`, `--all`        | Dump everything: modules, sources, assets, manifests and bytecode                                        |
| `-m`, `--modules`    | Also write one file per compiled module plus `manifest.json`                                             |
| `--sources`          | Also write the original sources recovered from the source maps                                           |
| `--assets`           | Also extract the non-JavaScript files the executable embeds                                              |
| `--bytecode`         | Also dump the bytecode regions that surround the JavaScript                                              |
| `--inspect`          | Report on the executable without writing anything                                                        |
| `--json`             | Emit the inspection report as JSON                                                                       |
| `--arch CPU`         | Pick a slice from a universal Mach-O by CPU type                                                         |
| `--chunk-size N`     | Boundary scan granularity (default 1000)                                                                 |
| `--threshold F`      | Non-text ratio that ends the JavaScript (default 0.3)                                                    |
| `--skip-existing`    | Never overwrite an existing output file                                                                  |
| `--lift`             | Lift the compiled functions of an AOT executable back to JavaScript                                      |
| `--lift-first N`     | First AOT unit to lift (default 0)                                                                       |
| `--lift-count N`     | Number of AOT units to lift, for a quick sample (default all)                                            |
| `-j`, `--jobs N`     | Worker processes for lifting (default one per CPU), or for formatting Electron scripts (default up to 4) |
| `--include PATTERN`  | Electron only: write just the archive paths that match a glob or substring; repeatable                   |
| `-q`, `--quiet`      | Suppress progress output                                                                                 |

```bash
unbuned droid.exe --inspect
unbuned droid.exe -a
unbuned droid.exe --inspect --json | jq .module_count
```

## Everything In One Dump

`--all` walks the whole bundle and writes a tree:

```text
output/droid/droid.js              merged JavaScript
output/droid/manifest.json         module offsets, sizes, flags
output/droid/modules/              one file per compiled module
output/droid/sources/              original sources, in their real tree
output/droid/sources/sources.json  which chunk each source came from
output/droid/assets/               embedded non-JavaScript assets
output/droid/assets/assets.json    frame offsets, sizes, kinds
output/droid/bytecode/             the JSC bytecode, one blob per module
```

On `droid.exe` that is 6,232 files in about four and a half seconds.

---

## Features

- Extract JavaScript from Bun-compiled executables with pure Python 3.7+
- Format, deobfuscate and deminify the recovered JavaScript with a built-in,
  dependency-free parser and printer
- Read Electron apps: unpack `app.asar` archives, split their webpack and
  rspack bundles into one formatted file per module, name modules from
  evidence in their own code, and report the prompts, feature flags and URLs
  the code holds
- Parse Windows PE `.bun` sections directly, and the `.bundata` sections of
  AOT builds
- Parse macOS Mach-O `__BUN,__bun` sections directly, thin or universal, and
  the `__BUN,__bun_data` sections of AOT builds
- Parse Linux/ELF `.bun` sections directly, 32-bit or 64-bit, either endianness
- Fall back to Bun magic-byte discovery when section metadata is unavailable
- Split the bundle into its individual compiled modules with a JSON manifest
- Recover every module's real embedded path from Bun's own module graph
- Recover the original pre-bundle sources and their real paths from the
  embedded source maps, Zstandard compressed, into a mirrored tree
- Extract every embedded non-JavaScript file, compressed or not, and name
  it from the graph
- Dump everything in one pass with `--all`
- Report whether the executable runs JavaScriptCore bytecode instead of source
- Read Bun AOT images (`--compile --aot`) and report their tables
- Lift AOT native code back to JavaScript for x86-64 and ARM64 builds on
  Windows, macOS and Linux, with its own instruction decoders
- Group lifted functions into their original source modules and name them
  from what the image records
- Write byte-exact output with no newline translation or lossy re-encoding
- Memory-map the input instead of loading it into RAM
- Save clean UTF-8 JavaScript to `output/<name>/<name>.js`
- Stay readable, hackable, and dependency-free

## Supported Targets

`unbuned` currently handles:

- Windows PE Bun executables
- macOS thin and universal (FAT) Mach-O Bun executables
- Linux/ELF Bun executables
- Other Bun-packed binaries when the bundle can be located through the Bun magic-byte fallback
- Bun AOT executables (`bun build --compile --aot`, image formats 6 and 8,
  written by Bun 1.4 and 1.5) on x86-64 and ARM64: Windows, macOS, and Linux
  glibc and musl builds
- Electron applications: an app folder, its executable's folder, or an
  `.asar` archive

## Splitting Into Modules

A Bun bundle is not one file. It is a NUL-delimited list of compiled modules,
each introduced by a `// @bun` header line. `--modules` writes them out
separately so you can grep, diff, and open them individually:

```bash
unbuned droid.exe -m
```

```text
output/droid/droid.js              19,799,652 bytes, all modules concatenated
output/droid/manifest.json         offsets, sizes, flags, file names
output/droid/modules/0000-chunk-m0vzr57a.js
output/droid/modules/0008-droid.js
...
```

Module names come from Bun's own module graph, so they are the real embedded
paths rather than guesses (see [Real File Names](#real-file-names)). When a
binary ships no readable graph, the name falls back to the module's first
import specifier. CommonJS modules get a `.cjs` extension, ES modules `.js`.

## Real File Names

Bun does not just concatenate your source. It compiles the whole program into
a single blob and, before that blob, writes a table describing every file it
embedded: the original path, the source text, any source map, the JSC bytecode,
and the loader and format it was compiled with.

That table is a `StandaloneModuleGraph`, and it is the reason `unbuned` can put
real names on things. Bun's build step appends it to the end of the `.bun`
section in a fixed order: the file records, a 32 byte `Offsets` struct, then
the literal marker `\n---- Bun! ----\n`.

```text
...file records...
Offsets   { byte_count, modules_ptr, entry_point_id, compile_exec_argv_ptr, flags }
TRAILER   "\n---- Bun! ----\n"
```

Finding the trailer from the end of the section locates the header, the header
points at the table, and the table is 52 bytes per file:

```text
name                  { u32 offset, u32 length }
contents              { u32 offset, u32 length }
sourcemap             { u32 offset, u32 length }
bytecode              { u32 offset, u32 length }
module_info           { u32 offset, u32 length }
bytecode_origin_path  { u32 offset, u32 length }
encoding              u8     0 binary, 1 latin1, 2 utf16
loader                u8     0 js, 1 jsx, 2 ts, 3 tsx, 4 json, 5 file, ...
module_format         u8     0 none, 1 esm, 2 cjs
side                  u8     0 server, 1 client
```

One detail matters more than it looks: every one of those offsets is relative
to the start of the section *plus* the section's own eight byte length header.
Missing that `+8` makes every pointer land eight bytes early, which is enough
to turn a whole table into garbage.

Records are written in load order, entry point first, then its static imports,
then dynamic imports breadth first. So a module's `contents` offset is exactly
where that module's text begins in the bundle, and matching a module to its
name is a dict lookup rather than a guess:

```text
modules named from module graph: 623 of 623
```

The graph also answers questions the bundle text cannot. For `droid.exe`:

```text
Module graph: 706 embedded files
Entry point: B:/~BUN/root/droid
Startup modules: 9 in the entry point's static import closure
Graph loaders: 623 jsx, 43 binary, 40 file
```

`entry_point_id` and the startup count come from the same header, and the
remaining flags decode to the compiler's own feature set (`has_source_hashes`,
`has_builtin_bytecode`, `has_bytecode_string_table`, and so on). All of it is
written to `manifest.json` under `module_graph`, and every module entry gains
the path the graph recorded for it.

What the graph cannot give you is the original import graph, or a name better
than the one the bundler chose. Bun has already hashed chunks to
`chunk-9fxe9jf7.js` by the time it writes the table. `unbuned` reports what the
compiler recorded and does not pretend to recover more.

## Formatting The Output

Bun ships minified code, and minified code is one enormous line per module.
`--format` runs the bundle through a built-in formatter, deobfuscator and
deminifier so the output reads like source, without installing anything:

```bash
unbuned droid.exe --format
unbuned droid.exe --format --indent 4 --wrap-at 120
unbuned droid.exe --all --format
```

### Why It Is Built In

Prettier, js-beautify, Babel and webcrack are Node packages. That is the wrong
shape for a Python tool that has to stay free of dependencies. `unbuned`
instead ships its own pipeline in the `jsformat` package, written in plain
Python:

- a complete ECMAScript parser (classes, private fields, async generators,
  optional chaining, `using` declarations, regular expressions and template
  literals told apart from division by the parser itself)
- a static deobfuscator that never runs the code it reads
- a deminifier that undoes what minifiers do, with scope checks before every
  rewrite that could change meaning
- a printer that lays code out the way Prettier does: groups that break only
  when they do not fit, hugged last arguments, broken member chains, trailing
  commas, and parentheses kept only where precedence needs them

The guarantee is that the program keeps its meaning. With deminifying turned
off the printed file parses to exactly the same syntax tree as the input, and
printing it again changes nothing. That is checked on whole production
Electron and Bun bundles, about 27 MB of code at a time, and the deminified
output is run under Node against the original. Code the parser cannot read
falls back to the older lexical beautifier, which only ever changes
whitespace, so formatting is never the reason an extraction fails.

### What It Does

Deobfuscation, all static:

- Dean Edwards `eval(function(p,a,c,k,e,d)...)` packers are unpacked
- `eval("...")`, `Function("...")()` and `new Function("...")()` with a
  constant argument are replaced by the code they would run
- obfuscator.io string arrays are inlined: the array, its rotation (worked out
  from the checksum loop), the plain, base64 and RC4 decoders, aliases,
  wrapper functions and argument tables, and the helpers are removed once
  nothing uses them
- JSFuck, AAEncode and JJEncode files are decoded
- URL-encoded files are decoded
- constant strings are folded: `"a" + "b"`, `String.fromCharCode(...)`,
  `atob`, `unescape`, `decodeURIComponent`, and `"..".split("").reverse().join("")`

Deminifying:

- comma sequences become separate statements
- `a && b()` and `a || b()` become `if` statements, and statement-level
  ternaries become `if`/`else` chains
- every `if`, loop and `else` body gets braces, and `else { if }` becomes `else if`
- `!0`, `!1`, `void 0` and `1/0` become `true`, `false`, `undefined` and
  `Infinity`, only where those names are not rebound
- `typeof x > "u"` becomes `typeof x === "undefined"`, and `"a" === x` becomes `x === "a"`
- `a["b"]` becomes `a.b`, `var a = 1, b = 2` becomes two declarations, and
  `for (; x;)` becomes `while (x)`
- `!function () {}()` loses its `!`, and `return a(), b` becomes two statements
- webpack module wrappers get `module`, `exports` and `require` as parameter
  names, renamed through every scope that does not shadow them

Layout:

- strings are decoded and re-quoted with the quote that needs fewer escapes,
  while invisible and unpaired characters stay escaped
- numbers are normalised: `1e3` is `1000`, `.5` is `0.5`, `0XFF` is `0xff`
- comments are kept where they were, and JSDoc blocks are re-aligned
- blank lines separate functions, classes, directives and imports

The pass is fast enough for whole bundles: a 5.4 MB minified bundle comes out
formatted in under 30 seconds, and the Electron splitter formats modules on
several worker processes at once.

## Electron Apps

Point `unbuned` at an Electron app folder, the folder of its executable, or an
`.asar` archive:

```bash
unbuned "C:/Program Files/SomeApp"
unbuned SomeApp/resources/app.asar -o output/someapp
unbuned SomeApp/resources/app.asar --include ".vite/build/*.js"
unbuned "C:/Program Files/SomeApp" -j 2
```

The archives are found under the folder itself, `resources`,
`app/resources` or `Contents/Resources`. For each one `unbuned`:

- reads the asar archive in pure Python, including files kept in
  `app.asar.unpacked`, and refuses any path that would leave the output folder
- writes every file out; scripts are formatted, everything else is copied
  byte for byte
- splits webpack and rspack bundles (node chunks, web chunks, ES module
  chunks and runtimes) into one file per module, with the module's wrapper
  parameters renamed to `module`, `exports` and `require`
- leaves the rest of the bundle in `_chunk.js`, with a placeholder pointing
  at the file that now holds each module, and records every module's id,
  file, line and naming evidence in `modules.json`
- writes `findings.md` and `findings.json` for the archive

```text
app.asar/
  .vite/build/main/
    _chunk.js
    modules.json
    modules/config-loader-2370.js
    modules/composer/attach-Kq9x.js
    modules/unnamed/5517.js
    vendor/lodash/8126.js
  findings.md
  findings.json
```

Scripts are formatted on worker processes. `-j N` sets how many (default up to
4, based on the CPU count), and `--include` limits which archive paths are
written, so a large app can be sampled without writing all of it.

### Module Names

A production bundle keeps no file names, so a module is only named when its
own code says something, and the evidence is written at the top of its file.
In order of trust:

1. a licence banner, or a fingerprint string unique to a known library, which
   files the module under `vendor/<package>/`
2. a class or error name the module sets, a logger or IPC channel name, or
   exported names long enough to have survived minification
3. the ids of its translated messages, which also group modules into a
   feature folder such as `modules/composer/`
4. a readable key-like string that no other module of the bundle uses

A module with no evidence keeps its id, under `modules/unnamed/`. A name is
never invented.

### Findings

`findings.md` lists, with the file and line of each one in the formatted
output:

- prompts: string and template literals that read as instructions to a model
- feature flags: the literal names passed to `checkGate`, `getFeatureGate`,
  `getExperiment`, `getLayer`, `getDynamicConfig`, `useGate` and similar
  calls
- URLs: every absolute `http`, `https`, `ws` and `wss` address, grouped by host

`findings.json` holds the same report with the full text of every prompt and
up to 20 locations for every flag and URL.

## Bytecode-Compiled Binaries

When a binary is built with `--bytecode`, the JavaScript you extract is the
*fallback* source. The bundle also carries a JavaScriptCore bytecode payload,
and that is what actually executes at runtime. `unbuned` reports this:

```text
Bytecode: JSC bytecode is embedded; 623 of 623 modules execute bytecode, not the source above
```

Use `--bytecode` to write the bytecode out. It writes one blob per module into
`bytecode/`, taken from the bytecode pointer and length the module graph
already records for each file:

```text
Bytecode blobs: 610 modules, 44959792 bytes of bytecode addressed by the graph
```

Slicing the section into a "head" before the JavaScript and a "tail" after it,
which is what this used to do, produces blobs that are mostly the module graph
and the source rather than bytecode. On one large binary that head was about
109 MB of mostly metadata. The pointer-driven path writes one real blob per
module (610 of them for `droid.exe`) and
`bytecode/index.json`, and falls back to head and tail only when a binary's
graph carries no pointers at all.

Every blob starts with the same header, and `unbuned` checks it:

```text
d8 7e 89 08 01 00 00 00 | 04 00 00 00 | 60 08 00 00
magic and version       | version      | declared length
```

The declared length matches the graph's recorded length for every module in
the binaries tested so far, which is a useful integrity check on the extraction.

Each module's own string pool is read too and recorded per module. In practice
those pools are dominated by JavaScriptCore runtime names such as `generator`,
`iterator` and `homeObject`, rather than application identifiers, and a
printable run sometimes runs one byte past the name it holds. Treat them as
leads. The literals that actually name things live in a shared table the
compiler appends once per binary, which `unbuned` does not read yet.

What `unbuned` does not do is turn bytecode back into JavaScript. JSC bytecode
is a register machine whose opcodes, register allocation and calling convention
are undocumented and change between releases, so reconstructing source from it
is a compiler backend rather than a parser. The blobs are written in a form a
disassembler can work from, but no disassembler is bundled.

## AOT Executables

`bun build --compile --aot` goes one step further than bytecode: Bun compiles
every JavaScript function to native machine code ahead of time and ships an
AOT image (`BUNAOT01`) instead of the bundle. There is no JavaScript left to
extract, so a plain extractor finds nothing. Claude Code is built this way.

`unbuned` recognizes these executables on its own. `--inspect` reports what
is inside the image:

```text
Container: pe (.bundata section, 236554277 bytes at offset 91975680)
AOT image: BUNAOT01 format 6, 229605376 bytes at offset 91992064 (found by graph pointer)
Machine code: 169685108 bytes at image offset 59916288
Compiled functions: 326579
Strings: 113330 identifiers, 62544 string words, 79541 coded texts
Flags: IsObfuscated, AdmitsUnknownJavaScript, LoadsModulesByName, ...
Obfuscated: function names and source positions are left out of the image
```

A plain run writes the image's tables to `output/<name>/`: `image.json`,
`identifiers.json`, `strings.json`, `string-constants.json`, and a plain
`strings.txt` of every string the program contains.

### Lifting to JavaScript

`--lift` turns the machine code back into JavaScript:

```bash
unbuned app.exe --lift                                   # everything, one worker per CPU
unbuned app.exe --lift -j 4                              # fewer workers, less memory
unbuned app.exe --lift --lift-first 0 --lift-count 2000  # quick sample
```

```text
Lifted <units> units in <seconds>s, <failures> failed: output/<name>/functions
```

The output is grouped by source module:

```text
output/<name>/functions/modules/       one file per source module, under its recorded path
output/<name>/functions/unplaced/      the few functions no module claims, in code order
output/<name>/functions/runtime.js     what the names the lifter invents mean
output/<name>/functions.json           every unit: file, FunctionID, name, what it creates and calls
output/<name>/stubs.cache              analysis cache that makes the next run faster
```

Modules keep the paths the bundler recorded, such as
`modules/src/entrypoints/cli.js`; bundler chunks keep their hashed names,
such as `modules/chunk-pq6ypxep.js`.

### What The Lifter Recovers

- **Control flow:** `if`/`else`, loops with `break` and `continue`, early
  returns, ternaries, and `&&` / `||` chains instead of jumps
- **Engine calls:** property reads and writes, method calls, `new`, element
  access, `Map` and `Set` methods, string comparisons such as
  `x === "literal"`, and type checks such as `typeof x === "string"`
- **Constants:** strings, numbers, booleans, `null` and `undefined`, object and
  array literals, and closures
- **Names:** function names the image records, class member names, names the
  program stores closures under, module variable names, and local names
  inferred from use (`error` in a `catch`, `i` for a loop counter, `result`
  for a returned value, a property name for its value)
- **Modules:** each function is placed in the source module it came from,
  using the module records in the image

### How Lifting Works

1. **Find the image** inside the PE, ELF or Mach-O container and detect the
   CPU architecture.
2. **Read the tables:** functions, modules, classes and object layouts,
   strings, call sites and the shared engine stubs.
3. **Decode the machine code** with the built-in x86-64 and ARM64 decoders.
4. **Classify the engine stubs** every function calls, once per image, and
   cache the result in `stubs.cache`.
5. **Lift each function:** build its control-flow graph, prune the engine's
   slow paths, follow registers and memory symbolically, and turn stub calls
   into the JavaScript operations they implement.
6. **Structure the code** into nested blocks and loops, copying small shared
   tails where that avoids a jump.
7. **Clean up:** fold temporaries, drop dead values, and rewrite branches
   into ternaries and `&&` / `||`.
8. **Name and place:** choose function and variable names, then write one
   file per source module.

Functions are lifted in parallel worker processes.

### Speed And Memory

A full lift is not instant. A program with 326,579 compiled functions takes
under 8 minutes on an 8-core, 16-thread desktop at `-j 16`, about a minute
and a half of it spent analyzing the shared stubs. Each worker process holds
its own copy of the image tables, roughly 600 MB, so `-j` trades speed for
memory: `-j 4` needs a few GB, while the default of one worker per CPU is
fastest. The first run
on an image also builds `stubs.cache`; later runs into the same output
directory reuse it.

### Reading The Output

The result is a reading aid, not source you can run:

- Functions without a recorded name are called `f<FunctionID>`, and a value
  several paths merge is called after the register that held it, such as
  `r_rax`
- An engine operation the lifter does not render yet stays as a call such as
  `__GetByIdAndCache()`, named after the engine's operation
- Engine state appears as `$instance.<name>`, and engine type checks as
  helpers such as `$hasJSType(x, "ArrayType")`; `runtime.js` explains them
- Control flow that cannot be placed as structured code is marked with a
  `/* goto L<address> */` comment
- Fields whose name the image does not record are written by offset, such as
  `object._18`

### AOT Limits

- Image formats 6 and 8 are supported. Format 8 has been checked on x86-64
  builds only, since Bun cannot cross-compile AOT images
- Obfuscated builds leave out most function names and all source positions,
  so most functions keep a numbered name
- Some jumps remain as `goto` comments, mostly in a few very large functions
- ARM64 output does not name object fields yet; x86-64 output does
- Lifted output of software you do not own is still that software's code; see
  [Ethical Use](#ethical-use)

## Embedded Assets

A Bun executable is not only JavaScript. Non-JavaScript files are embedded as
Zstandard frames inside the same section and never appear in the source at
all. `--assets` finds and extracts them:

```bash
unbuned droid.exe --assets
```

```text
Assets: 80 files in output/droid/assets [decompressed]
Asset names from module graph: 80 of 80
Referenced asset names: 1
```

`droid.exe` turns out to ship 80 of them, about 88 MB: native helpers such as
`rg.exe` and `keytar`, the `rust_pty` libraries for four platforms, and the
`SKILL.md` files its agent reads.

Their names come from the module graph, which records the real path for every
embedded file, so all 80 are named exactly. Two suffixes are Bun's plumbing
rather than part of the name and are removed: the trailing `.zst` that marks
the compressed frame, and the `.txt` Bun appends to keep a non-text asset on
its text pipeline. The content hash stays, because it is part of the name the
bundler recorded and dropping it would collide distinct assets that share a
stem:

```text
B:/~BUN/root/<name>.html-<hash>.txt.zst   ->  <name>.html-<hash>.html
B:/~BUN/root/<name>.md-<hash>.zst         ->  <name>.md-<hash>.md
```

Not every embedded file is compressed. `droid.exe` stores its native
helpers verbatim and its skills as UTF-16, so each file is sliced out at the
length the graph records, and the recorded encoding decides whether it is
written as stored or transcoded to UTF-8. A helper the bundler could not give
an extension ends its recorded name in a bare dot, which is why the payload's
own magic decides the extension:

```text
B:/~BUN/root/keytar-aabbccdd.              ->  keytar-aabbccdd.exe
B:/~BUN/root/fff_c-ddeeff00.dll           ->  fff_c-ddeeff00.dll
B:/~BUN/root/authentication.md-11223344.asset -> authentication.md-11223344.md
```

The last one is Bun's placeholder extension for files whose original one is
not part of the bundle, which strands the real extension inside the stem. The
recorded name is still used; only the extension is recovered.

A binary with no readable graph falls back to naming each file from its own
contents, taking the `name:` field of front matter, an HTML `<title>`, a
top-level heading, or a banner comment. Either way the exact section offset
lands in `assets.json`, and the graph's own path is recorded per asset under
`name`, so anything left as `asset-NNNN` can still be traced back.

The JavaScript refers to these files by their hashed names, so all of those
references are listed in `assets.json` under `referenced_names`.

Zstandard support is optional. When no binding is installed the frames are
still extracted, just left compressed as `.zst`:

```bash
pip install "unbuned[zstd]"
```
---

## Original Sources

`--sources` goes one level deeper than the bundle. Bun keeps the text every
module was built from, and the path of that text, inside the source map region
each module record points at. This is the only place the original TypeScript
survives, because the bundle itself has already been flattened into chunks.

```bash
unbuned droid.exe --sources
```

```text
Sources: 4914 files in output/droid/sources from 473 source maps [decompressed]
Original source bytes: 42,608,826
```

The record is not the JSON source map the bundler produced. Bun walks that
JSON once while compiling and writes a compact table instead, laid out by
`serialize_json_source_map_for_standalone` in `StandaloneModuleGraph.rs`:

| Offset | Contents                                                |
| ------ | ------------------------------------------------------- |
| `0`    | `u32` source count                                      |
| `4`    | `u32` length of the raw VLQ mapping                     |
| `8`    | one `{offset, length}` pointer per source path          |
| then   | one `{offset, length}` pointer per source text          |
| then   | the VLQ mapping blob                                    |
| then   | every path, then every source text Zstandard compressed |

Every offset is absolute within the record, which gives a usable anchor: the
first path must begin exactly where the pointers and the VLQ blob end. A
record that does not line up is rejected rather than half-read.

Paths are recorded relative to whichever file imported them, so a shared
dependency arrives as `../../node_modules/...`. Dropping the leading `..`
segments turns that back into the path the file actually had, and the tree
lands the way it was compiled:

```text
src/index.ts                                            the CLI entry point
src/exec/acpDaemonRunner.ts                             command runners
packages/logging/src/tracing/enums.ts                   a workspace package
node_modules/@opentelemetry/api/build/src/version.js     a dependency
```

For `droid.exe` that is 4,914 files and 42.6 MB of original source: 2,487
`node_modules` dependencies, 1,281 files of droid's own `src`, and 1,146
workspace `packages`.

The same file often backs more than one chunk. Those are written once and
listed in `sources/sources.json` under `duplicate`, alongside the chunk each
copy came from, so nothing is silently overwritten.

Not every build carries them. A binary compiled without source maps makes
`--sources` report nothing, and that is a property of the binary rather than
a failure.

---

## How Do You Extract JS From a Bun Executable?

Run the executable through `unbuned`:

```bash
unbuned droid.exe
```

**Output**

```text
Extracted: output/droid/droid.js
Size: 14,234,567 bytes
```

The extracted JavaScript will be saved to `output/<executable-name>/<executable-name>.js`.

---

## Real-World Samples

These are real Bun applications `unbuned` has been run against. The
extractions themselves are not committed, because they are other people's
code. Every number below can be reproduced locally with the command shown.

### 1. Factory Droid CLI (`droid.exe`)

- **Extracted:** 19.8 MB of JavaScript, 623 compiled modules
- **Contains:** agent logic, model configuration, application workflows

Factory CLI v0.232.0 (275 MB) is worth a full dump, and it is the binary that
exercises source recovery:

```bash
unbuned ~/bin/droid.exe -o output/droid/full --all --format
```

```text
Modules: 623 files in output\droid\full\modules
Assets: 80 files in output\droid\full\assets [decompressed]
Asset names from module graph: 80 of 80
Sources: 4914 files in output\droid\full\sources from 473 source maps
Original source bytes: 42,608,826
```

That is 5,623 files and 364 MB: 623 bundled chunks named from the graph
(entry point `B:/~BUN/root/droid`), 80 named assets including `rg.exe`,
`keytar`, the `rust_pty` libraries for four platforms, two sound effects
and the `SKILL.md` files, and 4,914 original sources. The full tree is
untracked because it is large; regenerate it with the command above.

### 2. Freebuff Desktop (`freebuff.exe`), 0.0.90

- **Extracted:** 7.4 MB of JavaScript, 1 compiled module
- **Contains:** the whole agent runtime, analytics, product and CLI flows
- **Source binary:** 142,377,472 bytes, `.bun` section of 26,960,459 bytes

This build is the exact opposite of the Cline sample below, and that is the
point. Freebuff ships a **pre-bundled, minified** executable: one `// @bun`
header, one module, one continuous 7.4 MB file of short mangled identifiers
(`zUA`, `xH`, `G8A`). A tool that only learned to split bundles would have
nothing to split here, and a tool that reported "1 module" without checking
would look broken rather than correct.

So the bundle carries a source map, and `--sources` turns it into the real
project:

```bash
unbuned freebuff.exe -o output/freebuff/full --all --format
```

```text
Modules: 1 files in output\freebuff\full\modules
Assets: 22 files in output\freebuff\full\assets [decompressed]
Asset names from module graph: 22 of 22
Referenced asset names: 0
Sources: 1241 files in output\freebuff\full\sources from 1 source maps [decompressed]
Original source bytes: 13,456,751
```

1,241 original sources, 13.5 MB of TypeScript recovered from a 7.4 MB minified
bundle: 681 `.js`, 383 `.ts`, 109 `.tsx`, 66 `.mjs`, 2 `.cjs` and one `.json`,
written out under the real project layout (`src/`, `common/`, `packages/`,
`sdk/`, `node_modules/`) with a `sources.json` index recording the original
path, section offset and section length of every one.

The 22 assets come back with real names because the graph names them, and they
say exactly what this binary is: five tree-sitter grammar WASM modules,
fifteen tree-sitter query files, the OpenTUI terminal DLL, and a bundled
`ripgrep`.

```text
0001-tree-sitter-javascript-nd0q4pe9.wasm    0011-opentui-f2aygf4h.dll
0003-tree-sitter-typescript-zxjzwt75.wasm    0021-rg-maqk0g78.exe
0005-tree-sitter-markdown-411r6y9b.wasm      0000-highlights-ghv9g403.scm
```

The recovered sources are the ones that were compiled in, not a guess. Sampling
39 of the 1,241 files and testing their string literals against the minified
bundle finds 135 of 320 present verbatim, with the rest dropped or inlined by
the minifier.

### 3. Slate (`slate.exe`), proprietary

- **Extracted:** 22.4 MB of formatted JavaScript, 2 compiled modules
- **Contains:** the full agent runtime, terminal emulator, and TUI

Slate is the one target here that ships no public source. Its npm package is
marked `Proprietary` and carries no repository field, so the only way to read
its code is to extract it. Both compiled modules are ESM, and the module
graph names every one of the 16 embedded files, which is why the assets come
back with real names instead of content hashes:

```text
0000-rust_pty-fazdxkv2.dll            0006-tree-sitter-markdown-411r6y9b.wasm
0002-tree-sitter-javascript-nd0q4pe9.wasm
0012-opentui-f2aygf4h.dll            0013-watcher-cn9g1cfm.node
```

The strings show what it is: an OpenCode fork with its own API host, carrying
`OPENCODE_` identifiers and `api.randomlabs.ai` endpoints throughout.

```bash
unbuned slate.exe -o output/slate/full --all --format
```

### 4. Amp CLI (`amp.exe`), 0.0.1790956876

- **Extracted:** 13.2 MB of formatted JavaScript, 2 compiled modules
- **Contains:** the full agent CLI, and the keyring bridge it loads natively
- **Source binary:** 103,919,952 bytes, `.bun` section of 17,745,205 bytes

This is the one sample in this repository whose JavaScript is **UTF-16**, and
it is the reason [`unbuned` detects the encoding](#utf-16-bundles) rather than
assuming plain bytes. The bundle marker sits eight bytes into the section and
every ASCII character behind it is followed by a padding NUL, so a byte-level
search for `// @bun` finds nothing and every text ratio reads as half binary.

The recovered bundle is ordinary JavaScript once decoded: it is valid UTF-8
with no NUL padding left in it, and `node --check` parses it cleanly. The
module graph names the entry point `B:/~BUN/root/amp-windows-x64.exe`, and the
one recovered asset is the native addon the CLI publishes to the page:

```text
0000-keyring.win32-x64-msvc-108knn1q.node    427,520 bytes
```

The graph also confirms the extraction independently. It records the entry
point at section offset 8 with a length of exactly 17,317,422 bytes, which is
precisely what `unbuned` emits, and the only other graph file is the keyring
addon. That is a much stronger check than "the output looks like JavaScript".

One thing to know if you use `--modules` on this build: the extractor reports
two module headers where the graph records one JavaScript file. The second
`// @bun` is the first line of a script held inside a template literal
(`xei = \`#!/usr/bin/env bun\n...`), so it starts a line without being a
module boundary. The concatenated `amp.js` is unaffected, because the boundary
between the two is inside a string and the file still parses. See
[Limitations](#limitations) for why that is left alone rather than special
cased.

### 5. Cline CLI (`cline.exe`), 3.0.68

- **Extracted:** 18.4 MB of JavaScript, 212 compiled modules
- **Contains:** the entire agent CLI, its TUI, and every tool it registers
- **Source binary:** 111,861,432 bytes, `.bun` section of 25,762,269 bytes

Cline is the opposite end of the spectrum from Freebuff: an **unbundled** build
with 212 separate ESM modules and 50 of them in the entry point's static import
closure. It is also the sample that produced the most bugs in this extractor,
because it is the first real binary whose module bodies are not cleanly
delimited.

Every module in a plain bundle is followed by a one byte NUL separator, and
`unbuned` used to keep that byte as part of the module. The two entry-adjacent
headers, which are written as `};\n\0#!/usr/bin/env bun\n// @bun`, hid the
real start of the next module behind a shebang that no module header pattern
could see. Three fixes came out of this target:

- the trailing separator byte is peeled off every module body
- a shebang before a header is recognised, recorded as that module's own
  prefix, and written back out ahead of it
- the formatter leaves a shebang alone instead of reindenting it into
  `#!/usr/bin / env bun`

The third one was the nastiest, because the formatter had been quietly
rewriting embedded payloads. The bundle contains tree-sitter query files as
raw bytes, and `build_formatter` was inserting spaces into their URL literals.
Splitting the text on NUL and only reformatting the pieces that are actually
JavaScript fixed it:

```text
# before, mangled by the formatter
"; Query from: https: //raw.githubusercontent.com/tree-sitter/..."

# after
"; Query from: https://raw.githubusercontent.com/tree-sitter/..."
```

That payload is also the one module of 212 that does not parse with
`node --check`, and it should not: it is a tree-sitter query file carried as a
`file` loader module, not JavaScript. `unbuned` flags it `embedded_asset` in
`manifest.json` so you know the parse failure is the data, not the extraction.
The other 211 modules parse clean.

The whole thing reassembles byte for byte:

```text
modules: 212
js length: 18386663
rebuilt length: 18386663
identical: True
graph named modules: 212
```

Write the module tree back out with `B:/~BUN/root/` rewritten to `./` and the
13 assets beside it, and the extracted CLI answers `--version` with the same
`3.0.68` as the real binary. All 19 read-only invocations tried against it
(`--version`, `--help`, and a `--help` on each subcommand) produced byte
identical output with matching exit codes.

```bash
unbuned cline.exe -o output/cline/full --all --format
```

These samples are the proof point. `unbuned` is built to rip useful code out of
real shipped Bun executables, not just synthetic fixtures.

## Why These Samples Matter

Reverse-engineering tools live or die on credibility. Testing against Droid, Slate, Freebuff, the Amp CLI and Cline makes the value concrete:

- every number above comes from a real shipped binary and one command
- most of the fixes in this tool came from one of these targets breaking it
- the extraction stays readable at multi-megabyte scale
- you can benchmark your own reversing workflow against the same targets

## What You Get Back

When extraction succeeds, you get:

- for a Bun executable, a clean `.js` file on disk: UTF-8 text without the
  surrounding binary junk, plus one file per module with `-m`
- for a Bun AOT executable, the image tables and one `.js` file per source
  module under `functions/`, with `functions.json` describing every unit
- for an Electron app, a readable tree of the app's files: one formatted file
  per bundle module, `modules.json` with the naming evidence, and
  `findings.md` and `findings.json` listing prompts, feature flags and URLs
- output that is ready for grep, static analysis, diffing, or manual review

That makes `unbuned` useful for both fast triage and deeper reversing sessions.

If you want to judge the extractor on something you know, compile a small app with `bun build --compile --sourcemap` and run `unbuned` on it. You should get your own files back, with their real names.

---

## How It Works

`unbuned` picks a pipeline from the input: a Bun executable, a Bun AOT
executable, or an Electron app. Each one is described below, and minified
code gets the same formatter wherever it turns up.

### Bun Executables

Regular Bun executables go through a multi-stage extraction:

1. **Format Detection:** detect the executable container and choose the best extraction path.
2. **Section Discovery:** locate `.bun` in PE and ELF files, or `__BUN,__bun` in Mach-O files (`.bundata` and `__BUN,__bun_data` in AOT builds).
3. **Universal Slice Selection:** pick an architecture from a FAT Mach-O, or the first one.
4. **Magic-Byte Fallback:** search for the Bun bundle marker when section metadata is not enough.
5. **JavaScript Marker Detection:** find the `// @bun` marker that denotes the bundle start.
6. **Module Discovery:** walk the NUL-delimited `// @bun` headers to index every module.
7. **Boundary Detection:** measure non-printable byte ratios to find the transition from code to binary data.
8. **Boundary Refinement:** use markers like `//# debugId=`, `//# sourceMappingURL=`, and `})();` to stop cleanly.
9. **Tail Trimming:** place the exact end of the last module and drop trailing bytecode.
10. **Extraction:** write the recovered JavaScript as raw bytes to `output/<name>/<name>.js`.

### AOT Images

An AOT executable has no bundle to walk. `unbuned` finds the `BUNAOT01` image
inside the container, reads its tables, decodes the machine code with its own
x86-64 and ARM64 decoders, and lifts each function. The steps are listed in
[How Lifting Works](#how-lifting-works).

### Electron Archives

1. **Locate:** find the `.asar` archives under the folder, in `resources`,
   in `app/resources` or in `Contents/Resources`.
2. **Read:** parse each archive in pure Python, including the files in
   `app.asar.unpacked`, and refuse any path that would leave the output folder.
3. **Format:** parse and reprint every script on worker processes, and copy
   everything else byte for byte.
4. **Split:** separate webpack and rspack bundles into one file per module,
   renaming each wrapper's parameters to `module`, `exports` and `require`.
5. **Name:** name a module only from evidence in its own code.
6. **Report:** write `modules.json`, `findings.md` and `findings.json`.

### Formatting And Deobfuscation

1. **Unpack:** undo packers and encoders statically: Dean Edwards packers,
   obfuscator.io string arrays, JSFuck, AAEncode, JJEncode and URL-encoded
   files.
2. **Parse:** a complete ECMAScript parser builds the syntax tree, with scope
   analysis for every rewrite that could change meaning.
3. **Deminify:** rewrite minifier idioms back into plain JavaScript, and fold
   constant strings.
4. **Print:** a Prettier-style printer lays the tree out, breaking groups only
   when they do not fit.
5. **Fall back:** code the parser cannot read goes through the older lexical
   beautifier, which only changes whitespace.

### UTF-16 Bundles

Most Bun builds store the bundle as plain bytes, but some ship the whole
JavaScript region as UTF-16, where every ASCII character is followed by a
padding NUL. `amp.exe` (the Amp CLI) is one of these. Such a bundle defeats a
plain byte search for the `// @bun` marker, and every byte-level text ratio
reads as roughly half binary.

`unbuned` detects this without being told. It looks for the marker as plain
bytes first and then as UTF-16 in either byte order, and threads the detected
encoding through the boundary scan, module splitting and header parsing.
Classification switches from `bytes.translate` over raw bytes to
`str.translate` over decoded code units, because the low byte of an accented
Latin letter or a Cyrillic character is itself an unprintable value, and
sampling low bytes alone would stop the scan early inside ordinary source.

Offsets stay in the original byte space throughout, so module offsets, the
module graph and the manifest still describe the file as it sits on disk. The
text is decoded to UTF-8 only where it is actually consumed: filenames, asset
paths, and the files written out. `manifest.json` records what was found under
`javascript.encoding`.

This holds for every container format, not just PE. Mach-O and universal
Mach-O terminate their bundle with a NUL instead of padding it out to the end
of the section, and in UTF-16 that padding NUL follows every ASCII character,
so the terminator has to be located on the code unit grid or the scan stops one
byte in. The test suite covers PE, Mach-O, universal Mach-O and ELF in both
byte orders.

### Boundary Detection Algorithm

The extractor uses a practical heuristic tuned for real Bun payloads:

- analyzes chunks for non-printable character ratios
- looks for source map comments (`//# sourceMappingURL=`)
- detects debug markers (`//# debugId=`)
- identifies IIFE closures (`})();`)
- validates binary-looking data after potential boundaries
- narrows to the transition with a coarse pass, then a fine pass, then lands on
  the exact code unit rather than stopping at a window edge
- byte classification runs through `bytes.translate`, so a 150 MB section is
  scanned inside CPython's C layer rather than a Python-level loop
- UTF-16 bundles are classified with `str.translate` over decoded code units
  instead, because a low-byte sample misreads ordinary non-ASCII source

### Why the Tail Is Trimmed Forwards

The structured data that follows the JavaScript is not always dense binary. Bun
interleaves printable bytes into its metadata, so the trailing region can sit
around 60% non-text while ordinary source sits under 10%. A backwards window
scan can therefore only ever land within one window of the true boundary, and
some compiled modules legitimately contain NUL bytes, so a NUL terminator is
not a reliable stop either.

`unbuned` instead scans *forwards* from the last module header, which is known
to be text, and stops where the density rises.

Clamping that result to the statistical cap is not good enough on its own. The
cap lands on a chunk boundary, and the chunk that trips the threshold usually
*begins* with real source and ends with the blob, so the clamp throws that
source away. `unbuned` therefore distinguishes two cases. If a binary window
was located before the cap, the boundary is settled there and refined to the
exact code unit. If none was, the cap is sitting inside source, and the
boundary is the first non-text code unit after it. Either way the result is a
code-unit boundary, never a window boundary, and a trailing sweep removes any
blob that rode along with it.

The practical benefit is that the output ends where the source ends. On
`amp.exe` this recovered the final `export default b3n();` that a cap-aligned
boundary cut mid-token, and the bundle now parses under `node --check`. The
practical cost is bounded: when a bundle genuinely ends on a long run of
control characters, the boundary can land a few bytes early.

---

## Use Cases

- **Reverse Engineering:** understand how a Bun or Electron application works without building a full decompiler first
- **Security Research:** inspect shipped Bun and Electron apps for risky logic, hard-coded secrets, network endpoints, or attack surface
- **Malware Analysis:** peel back Bun-packed droppers, loaders, or suspicious tooling, and read the scripts of a trojanised Electron app
- **Code Recovery:** recover source when the original project is gone but the executable or app folder survives, including Bun AOT builds that ship only machine code
- **Deobfuscation:** turn a packed or minified bundle into code you can read, statically and without running it
- **Learning:** study how real apps package code, dependencies, and runtime behavior
- **CTF / Challenge Work:** speed up bundle extraction during time-boxed reversing tasks

---

## Requirements

- Python 3.7 or higher
- No external dependencies, and no Node.js, npm or Bun to run it
- Optional: `zstandard`, to unpack the Zstandard-compressed files some bundles
  embed; without it those files are kept compressed
- For the test suite only: `pytest`, and `capstone` to cross-check the
  instruction decoders (those checks are skipped when it is missing)

---

## Limitations

- Extracts bundled JavaScript and embedded assets, not native modules
- Module and asset names are the paths the bundler recorded, so a hashed
  `chunk-9fxe9jf7.js` stays hashed and the original import graph is not
  recovered
- Original sources only exist when the build embedded source maps, and
  what comes back is the pre-bundle text, not the original repository
- When a binary ships no readable module graph, filenames fall back to being
  inferred from content
- Module headers are found by anchoring to line starts, so a `// @bun` line that
  sits inside a template literal can be mistaken for a boundary. This never
  corrupts the concatenated `.js`, which stays a single correct stream, but it
  can produce a bad slice in `--modules`. Telling the two apart properly needs
  JavaScript-level string tracking, so `unbuned` does not guess: on builds like
  the Amp CLI, cross-check `--modules` against the module graph, which is
  authoritative
- `--format` rewrites minified idioms into plain JavaScript, but it does not
  invent names: minified local names stay as they are, apart from the webpack
  module wrapper parameters
- Deobfuscation is static. A decoder is only undone when its result can be
  worked out without running code, so custom or self-defending obfuscation,
  control-flow flattening and dead-code injection are left in place
- Electron module names come only from evidence in the code. Most modules of a
  production bundle carry none and keep their numeric id
- JSC bytecode is dumped raw, not decompiled
- Lifting a Bun AOT executable back to JavaScript (`--lift`) takes time on
  large programs: a full lift of a program with 326,579 compiled functions
  takes under 8 minutes on an 8-core, 16-thread desktop. Use `--lift-count`
  for a quick sample and `-j` to choose the number of worker processes. See [AOT Limits](#aot-limits) for the rest
- The end of the JavaScript region is found statistically and then snapped to
  a code-unit boundary, so it can still land a few bytes early when a bundle
  ends on a run of control characters
- Some obfuscated code will still require manual analysis

---

## Contributing

Contributions are welcome, especially around:

- more fixture coverage
- JSC bytecode analysis
- better boundary heuristics
- more formatter layout rules
- additional real-world Bun samples

Run the tests with:

```bash
python -m unittest discover -s tests -v
```

Bug reports, PRs, and extraction results are all useful.

---

## Ethical Use

This tool is meant for legitimate reverse engineering, malware analysis, security research, learning, and recovery work. Respect licenses, contracts, and local law. Use it responsibly.

Extracted or lifted code still belongs to whoever wrote the program. Analyze software you are allowed to analyze, and do not redistribute what you recover from software you do not own.

---

## Related Projects

- [asar](https://github.com/electron/asar) - Extract Electron `app.asar` archives
- [pkg](https://github.com/vercel/pkg) - Package Node.js apps into executables
- [nexe](https://github.com/nexe/nexe) - Create standalone Node.js executables

---

## Acknowledgements

The AOT reader and lifter are written from scratch, but these projects and papers helped along the way:

- [Bun](https://github.com/oven-sh/bun) and [WebKit](https://github.com/WebKit/WebKit) - the sources that define the AOT image format and the engine's object layouts
- [ida-bun-aot-loader](https://github.com/19h/ida-bun-aot-loader) by [19h](https://github.com/19h) - a useful cross-check while reading parts of the image format
- [zword](https://github.com/sai2fast/zword) - ideas for control-flow structuring and output cleanup
- [angr](https://github.com/angr/angr) and the SAILR paper ("Ahoy SAILR! There is No Need to DREAM of C", USENIX Security 2024) - goto removal by duplicating shared code
- "No More Gotos" (Yakdan et al., NDSS 2015) - condition-based structuring
- [Ghidra](https://github.com/NationalSecurityAgency/ghidra) and [RetDec](https://github.com/avast/retdec) - variable merging and readable naming
- [wakaru](https://github.com/pionxzh/wakaru) and [webcrack](https://github.com/j4k0xb/webcrack) - rule-based renaming and deminifying of JavaScript
- [de4js](https://github.com/lelinhtinh/de4js) - the set of packers and encoders worth undoing; `unbuned` decodes them statically instead of running them
- [Prettier](https://github.com/prettier/prettier) - the layout the formatter follows
- [capstone](https://github.com/capstone-engine/capstone) - used by the test suite to check our x86-64 and ARM64 decoders

---

<div align="center">

**Built for people who would rather read the app than speculate about it**

[Star this repo](https://github.com/vibheksoni/unbuned) if you find it useful.

</div>

---

## License

MIT License - see [LICENSE](https://github.com/vibheksoni/unbuned/blob/master/LICENSE) for details.

---

## Author

[vibheksoni](https://github.com/vibheksoni)

If this repo helps you crack open a Bun executable, an Electron app or a minified bundle faster, that is exactly what it was built for.

Currently open to work. If you're looking for someone with security research, reverse engineering, malware analysis, or full-stack development experience, hit me up.

- X/Twitter: [@ImVibhek](https://x.com/ImVibhek)
- Website: [vibheksoni.com](https://vibheksoni.com/)
- Security Blog: [opendoors.wtf](https://opendoors.wtf/)
- GitHub: [vibheksoni](https://github.com/vibheksoni)

---

_Remember: with great power comes great responsibility. Use this tool ethically and legally._
