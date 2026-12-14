/**
 * Colab-style rich-text (Word / Google Docs / LMS HTML) to Markdown clipboard paste helper.
 * Uses native DOMParser (zero extra dependencies) and leaves plain-text / Ctrl+Shift+V pastes untouched.
 */
import { isSafeExternalUrl } from './authHeaders';

const STRIP_TAGS = new Set(['SCRIPT', 'STYLE', 'META', 'LINK', 'TITLE', 'XML', 'NOSCRIPT', 'HEAD']);
const RICH_SELECTOR = 'h1,h2,h3,h4,h5,h6,table,ul,ol,blockquote,strong,b,em,i,a[href],code,pre,p';
const WORD_HEADING_RE = /MsoHeading(\d)/i;
const WORD_TITLE_RE = /\bMsoTitle\b/i;
const WORD_SUBTITLE_RE = /\bMsoSubtitle\b/i;

function normalizeSpaces(text) {
  return String(text || '').replace(/\u00a0/g, ' ').replace(/\r\n?/g, '\n');
}

function escapeTableCell(text) {
  return normalizeSpaces(text).replace(/\n+/g, ' ').replace(/\|/g, '\\|').trim();
}

function getWordHeadingLevel(el) {
  const cls = String(el.getAttribute?.('class') || '');
  const headingMatch = cls.match(WORD_HEADING_RE);
  if (headingMatch) return Math.min(6, Math.max(1, Number(headingMatch[1])));
  if (WORD_TITLE_RE.test(cls)) return 1;
  if (WORD_SUBTITLE_RE.test(cls)) return 2;
  return 0;
}

function hasRichHtmlStructure(root, plainText) {
  if (!root) return false;
  // Preserve already-formatted Markdown pasted from code editors (e.g. VS Code copies styled <div>s)
  if (plainText && /(?:^|\n)(?:#{1,6}\s|```|\|\s*---)/.test(plainText)) {
    return false;
  }
  const richNodes = root.querySelectorAll(RICH_SELECTOR);
  if (richNodes.length === 0) return false;
  if (root.querySelector('h1,h2,h3,h4,h5,h6,table,ul,ol,blockquote,strong,b,em,i,a[href],code,pre')) {
    return true;
  }
  return root.querySelectorAll('p').length >= 2 || Boolean(root.querySelector('[class*="Mso"]'));
}

function convertTable(tableEl) {
  const rows = Array.from(tableEl.querySelectorAll('tr')).map((tr) =>
    Array.from(tr.children)
      .filter((c) => c.tagName === 'TH' || c.tagName === 'TD')
      .map((cell) => escapeTableCell(serializeChildren(cell)))
  ).filter((r) => r.length > 0 && r.some((cell) => cell.length > 0));

  if (rows.length === 0) return '';
  const colCount = Math.max(...rows.map((r) => r.length));
  const padRow = (r) => Array.from({ length: colCount }, (_, i) => r[i] || '');
  const header = padRow(rows[0]);
  const separator = Array.from({ length: colCount }, () => '---');
  const body = rows.slice(1).map(padRow);
  const lines = [
    `| ${header.join(' | ')} |`,
    `| ${separator.join(' | ')} |`,
    ...body.map((r) => `| ${r.join(' | ')} |`),
  ];
  return `\n\n${lines.join('\n')}\n\n`;
}

function convertList(listEl, ordered, depth = 0) {
  const indent = '  '.repeat(depth);
  const items = Array.from(listEl.children).filter((c) => c.tagName === 'LI');
  const lines = items.map((li, idx) => {
    const bullet = ordered ? `${idx + 1}. ` : '- ';
    const content = serializeChildren(li, depth + 1).trim().replace(/\n{2,}/g, '\n');
    return `${indent}${bullet}${content}`;
  });
  return lines.length ? `\n\n${lines.join('\n')}\n\n` : '';
}

function convertInlineStyle(el, inner) {
  const style = String(el.getAttribute?.('style') || '').toLowerCase();
  let result = inner;
  const trimmed = result.trim();
  if (!trimmed) return result;
  const isBold = /font-weight\s*:\s*(bold|[6-9]00)/.test(style);
  const isItalic = /font-style\s*:\s*italic/.test(style);
  if (isBold && !trimmed.startsWith('**')) result = `**${trimmed}**`;
  if (isItalic && !trimmed.startsWith('*')) result = `*${result.trim()}*`;
  return result;
}

function serializeInlineElement(tag, el, inner) {
  if (tag === 'STRONG' || tag === 'B') {
    const text = inner.trim();
    return text ? `**${text}**` : '';
  }
  if (tag === 'EM' || tag === 'I') {
    const text = inner.trim();
    return text ? `*${text}*` : '';
  }
  if (tag === 'CODE') {
    const text = normalizeSpaces(el.textContent || '').trim();
    return text ? `\`${text.replace(/`/g, '\\`')}\`` : '';
  }
  if (tag === 'A') {
    const href = (el.getAttribute('href') || '').trim();
    const label = inner.trim() || href;
    return href && (isSafeExternalUrl(href) || href.startsWith('mailto:'))
      ? `[${label}](${href})`
      : label;
  }
  if (tag === 'SPAN') {
    return convertInlineStyle(el, inner);
  }
  return inner;
}

function serializeElement(el, listDepth = 0) {
  const tag = el.tagName;
  if (!tag || STRIP_TAGS.has(tag)) return '';
  if (tag === 'BR') return '\n';
  if (tag === 'HR') return '\n\n---\n\n';
  if (tag === 'TABLE') return convertTable(el);
  if (tag === 'UL') return convertList(el, false, listDepth);
  if (tag === 'OL') return convertList(el, true, listDepth);
  if (tag === 'PRE') {
    const code = normalizeSpaces(el.textContent || '').replace(/\n+$/, '');
    return code.trim() ? `\n\n\`\`\`\n${code}\n\`\`\`\n\n` : '';
  }

  const inner = serializeChildren(el, listDepth);
  if (/^H[1-6]$/.test(tag)) {
    const text = inner.trim().replace(/\n+/g, ' ');
    return text ? `\n\n${'#'.repeat(Number(tag[1]))} ${text}\n\n` : '';
  }
  if (tag === 'P') {
    const text = inner.trim();
    if (!text) return '';
    const wordLevel = getWordHeadingLevel(el);
    return wordLevel ? `\n\n${'#'.repeat(wordLevel)} ${text.replace(/\n+/g, ' ')}\n\n` : `\n\n${text}\n\n`;
  }
  if (tag === 'DIV') {
    const text = inner.trim();
    return text ? `\n\n${text}\n\n` : '';
  }
  if (tag === 'BLOCKQUOTE') {
    const quoted = inner.trim().split('\n').map((ln) => `> ${ln}`).join('\n');
    return quoted ? `\n\n${quoted}\n\n` : '';
  }
  return serializeInlineElement(tag, el, inner);
}

function serializeChildren(node, listDepth = 0) {
  let out = '';
  for (const child of node.childNodes) {
    if (child.nodeType === 3) {
      out += normalizeSpaces(child.nodeValue || '').replace(/[ \t]+/g, ' ');
    } else if (child.nodeType === 1) {
      out += serializeElement(child, listDepth);
    }
  }
  return out;
}

/**
 * Convert a rich HTML string (e.g. from Word, Google Docs, or LMS) into clean GFM Markdown.
 */
export function htmlToMarkdown(html) {
  if (!html || typeof html !== 'string' || typeof DOMParser === 'undefined') return '';
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const raw = serializeChildren(doc.body);
  return raw
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

/**
 * Extract Markdown from a ClipboardEvent's clipboardData if rich HTML is present.
 * Returns null when native plain-text paste should be used instead.
 */
export function extractMarkdownFromClipboard(clipboardData) {
  if (!clipboardData || typeof clipboardData.getData !== 'function') return null;
  const html = clipboardData.getData('text/html');
  if (!html || !html.trim() || typeof DOMParser === 'undefined') return null;
  const plain = clipboardData.getData('text/plain') || '';
  const doc = new DOMParser().parseFromString(html, 'text/html');
  if (!hasRichHtmlStructure(doc.body, plain)) return null;
  const md = htmlToMarkdown(html);
  return md || null;
}

/**
 * Reusable onPaste handler for Markdown <textarea> inputs.
 * Splices converted Markdown at the current selection and preserves caret position.
 */
export function applyMarkdownPaste(event, currentValue, onChange) {
  const converted = extractMarkdownFromClipboard(event?.clipboardData);
  if (!converted) return false;
  event.preventDefault();
  const target = event.currentTarget || event.target;
  const src = String(currentValue || '');
  const start = typeof target?.selectionStart === 'number' ? target.selectionStart : src.length;
  const end = typeof target?.selectionEnd === 'number' ? target.selectionEnd : start;
  const nextValue = `${src.slice(0, start)}${converted}${src.slice(end)}`;
  onChange(nextValue);
  const nextCaret = start + converted.length;
  if (typeof requestAnimationFrame === 'function' && target && typeof target.setSelectionRange === 'function') {
    requestAnimationFrame(() => {
      try {
        target.setSelectionRange(nextCaret, nextCaret);
      } catch {}
    });
  }
  return true;
}
