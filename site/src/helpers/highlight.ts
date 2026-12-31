import { escapeHtml as escape } from './text';

export type Language = 'js' | 'sh' | 'md' | 'tree' | 'text';

type Rule = [string, RegExp];

const jsRules: Rule[] = [
  ['t-c', /\/\/[^\n]*|\/\*[\s\S]*?\*\//],
  ['t-s', /"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`/],
  [
    't-k',
    /\b(?:async|await|break|case|catch|class|const|continue|default|delete|do|else|export|false|for|from|function|if|import|in|instanceof|let|new|null|return|switch|this|throw|true|try|typeof|undefined|var|void|while|yield)\b/,
  ],
  ['t-n', /\b(?:0x[\da-fA-F]+|\d+(?:\.\d+)?)\b/],
  ['t-f', /[A-Za-z_$][\w$]*(?=\s*\()/],
];

const shRules: Rule[] = [
  ['t-s', /"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'/],
  ['t-c', /#[^\n]*/],
  ['t-o', /(?<=^|\s)-{1,2}[A-Za-z][\w-]*/],
  ['t-f', /\b(?:python|git|cd|node|npm|bun|pip)\b|(?<=^|\n)unbuned\b/],
];

const mdRules: Rule[] = [
  ['t-h', /(?<=^|\n)#{1,6} [^\n]*/],
  ['t-k', /(?<=^|\n)- /],
  ['t-s', /"(?:\\.|[^"\\\n])*"/],
  ['t-f', /https?:\/\/[^\s"]+/],
  ['t-loc', /[\w./-]+\.(?:js|json|md):\d+/],
];

const treeRules: Rule[] = [
  ['t-d', /[\w.@/-]*\/(?=\s|$)/],
  ['t-file', /[\w.-]+\.(?:js|json|md)(?=\s|$)/],
];

const rulesFor: Record<Language, Rule[]> = {
  js: jsRules,
  sh: shRules,
  md: mdRules,
  tree: treeRules,
  text: [],
};

export const highlight = (code: string, language: Language): string => {
  const rules = rulesFor[language];
  if (rules.length === 0) {
    return escape(code);
  }
  const pattern = new RegExp(rules.map(([, source]) => `(${source.source})`).join('|'), 'g');
  let html = '';
  let cursor = 0;
  for (const match of code.matchAll(pattern)) {
    const start = match.index ?? 0;
    const rule = rules.findIndex((_, index) => match[index + 1] !== undefined);
    html += escape(code.slice(cursor, start));
    html += `<span class="${rules[rule][0]}">${escape(match[0])}</span>`;
    cursor = start + match[0].length;
  }
  return html + escape(code.slice(cursor));
};
