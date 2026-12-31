import { issues, readme, releases, repo } from './site';

export interface FooterLink {
  label: string;
  href: string;
}

export interface FooterColumn {
  title: string;
  links: FooterLink[];
}

export const tagline = 'Reverse the JavaScript inside your apps.';

export const columns: FooterColumn[] = [
  {
    title: 'Project',
    links: [
      { label: 'Repository', href: repo },
      { label: 'Releases', href: releases },
      { label: 'Issues', href: issues },
      { label: 'README', href: readme },
    ],
  },
  {
    title: 'Examples',
    links: [
      { label: 'Factory Droid', href: `${readme}#1-factory-droid-cli-droidexe` },
      { label: 'Freebuff', href: `${readme}#2-freebuff-desktop-freebuffexe-0090` },
      { label: 'Slate', href: `${readme}#3-slate-slateexe-proprietary` },
      { label: 'Amp CLI', href: `${readme}#4-amp-cli-ampexe-001790956876` },
      { label: 'Cline CLI', href: `${readme}#5-cline-cli-clineexe-3068` },
    ],
  },
  {
    title: 'Elsewhere',
    links: [
      { label: 'FreeTheAI', href: 'https://freetheai.org' },
      { label: 'Freebuff', href: 'https://freebuff.dev' },
      { label: 'opendoors.wtf', href: 'https://opendoors.wtf' },
      { label: 'vibheksoni.com', href: 'https://vibheksoni.com' },
    ],
  },
  {
    title: 'Author',
    links: [
      { label: 'GitHub', href: 'https://github.com/vibheksoni' },
      { label: 'X', href: 'https://x.com/ImVibhek' },
      { label: 'Support the work', href: 'https://buymeacoffee.com/vibheksoni' },
    ],
  },
];
