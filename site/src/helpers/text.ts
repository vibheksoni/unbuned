export const escapeHtml = (text: string): string =>
  text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');

export const withFlags = (text: string): string =>
  escapeHtml(text).replace(/(^|\s|\()(--?[A-Za-z][\w-]*)/g, '$1<span class="nowrap">$2</span>');
