/**
 * Smart Code-Paste Formatting Utility for Notebook AI Copilot Chat
 * ----------------------------------------------------------------
 * Detects code snippets from VS Code (`vscode-editor-data`), rich HTML (`<pre>`/`<code>`),
 * or multi-line code heuristics and wraps them cleanly in fenced Markdown code blocks.
 */

const MODE_ALIASES = {
  py: 'python',
  python: 'python',
  python3: 'python',
  js: 'javascript',
  javascript: 'javascript',
  javascriptreact: 'jsx',
  jsx: 'jsx',
  ts: 'typescript',
  typescript: 'typescript',
  typescriptreact: 'tsx',
  tsx: 'tsx',
  sql: 'sql',
  sh: 'bash',
  shell: 'bash',
  shellscript: 'bash',
  bash: 'bash',
  zsh: 'bash',
  json: 'json',
  jsonc: 'json',
  r: 'r',
  markdown: 'markdown',
  md: 'markdown',
  yaml: 'yaml',
  yml: 'yaml',
  html: 'html',
  css: 'css',
};

function normalizeLang(raw) {
  const key = String(raw || '').trim().toLowerCase();
  if (!key) return '';
  return MODE_ALIASES[key] || (/^[a-z0-9_+-]{1,20}$/.test(key) ? key : '');
}

function isInsideCodeFence(textBeforeCursor) {
  const matches = String(textBeforeCursor || '').match(/^\s*`{3,}/gm);
  return Boolean(matches && matches.length % 2 === 1);
}

function dedentCode(raw) {
  const normalized = String(raw || '').replace(/\r\n?/g, '\n');
  const lines = normalized.split('\n');
  const nonEmpty = lines.filter((ln) => ln.trim().length > 0);
  if (!nonEmpty.length) return '';
  let minIndent = Infinity;
  for (const ln of nonEmpty) {
    const m = ln.match(/^[ \t]*/);
    minIndent = Math.min(minIndent, m ? m[0].length : 0);
  }
  const trimmedLines = minIndent > 0 && Number.isFinite(minIndent)
    ? lines.map((ln) => ln.slice(minIndent))
    : lines;
  return trimmedLines.join('\n').replace(/^\n+|\n+$/g, '');
}

function detectFromVscodeData(clipboardData) {
  try {
    const raw = clipboardData?.getData?.('vscode-editor-data');
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return { isCode: true, language: normalizeLang(parsed?.mode) };
  } catch {
    return null;
  }
}

function detectFromHtml(clipboardData) {
  const html = clipboardData?.getData?.('text/html') || '';
  if (!html || typeof DOMParser === 'undefined') return null;
  try {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const codeEl = doc.querySelector('pre code') || doc.querySelector('code') || doc.querySelector('pre');
    if (!codeEl) return null;
    const hasPre = Boolean(doc.querySelector('pre'));
    const classStr = `${codeEl.className || ''} ${codeEl.parentElement?.className || ''}`;
    const langMatch = classStr.match(/(?:language-|lang-|highlight-source-)([a-z0-9_+-]+)/i);
    if (hasPre || langMatch) {
      return { isCode: true, language: normalizeLang(langMatch?.[1] || '') };
    }
    return null;
  } catch {
    return null;
  }
}

function detectFromPlainCodeHeuristic(plainText) {
  const lines = plainText.split('\n').filter((ln) => ln.trim().length > 0);
  if (lines.length < 2) return null;

  const pyHits = lines.filter((ln) => /^\s*(?:def |class |import |from \S+ import |for .+ in |if .+:|elif .+:|else:|return |print\(|pd\.|np\.|plt\.|sns\.|df\[)/.test(ln)).length;
  if (pyHits >= 2 || (pyHits >= 1 && lines.some((ln) => /^\s{2,}\S/.test(ln)))) {
    return { isCode: true, language: 'python' };
  }

  const sqlHits = lines.filter((ln) => /^\s*(?:SELECT|FROM|WHERE|JOIN|GROUP BY|ORDER BY|INSERT INTO|CREATE TABLE)\b/i.test(ln)).length;
  if (sqlHits >= 2) {
    return { isCode: true, language: 'sql' };
  }

  const jsHits = lines.filter((ln) => /^\s*(?:const |let |var |function |import .+ from |export |return |=>)/.test(ln) || /[;{}]\s*$/.test(ln)).length;
  if (jsHits >= 2) {
    return { isCode: true, language: 'javascript' };
  }

  return null;
}

/**
 * Inspect a paste event's clipboardData and return a fenced Markdown insertion
 * if the pasted payload is a multi-line code snippet, or `null` to allow native paste.
 */
export function formatPastedCode(clipboardData, existingText = '', selectionStart = 0, selectionEnd = 0) {
  if (!clipboardData || typeof clipboardData.getData !== 'function') return null;

  const rawPlain = String(clipboardData.getData('text/plain') || '').replace(/\r\n?/g, '\n');
  if (!rawPlain.trim() || !rawPlain.includes('\n')) {
    return null;
  }

  const safeStart = Math.max(0, Math.min(Number(selectionStart) || 0, existingText.length));
  const safeEnd = Math.max(safeStart, Math.min(Number(selectionEnd) || safeStart, existingText.length));
  const before = existingText.slice(0, safeStart);
  const after = existingText.slice(safeEnd);

  if (isInsideCodeFence(before)) {
    return null;
  }

  const detected =
    detectFromVscodeData(clipboardData)
    || detectFromHtml(clipboardData)
    || detectFromPlainCodeHeuristic(rawPlain);

  if (!detected?.isCode) {
    return null;
  }

  const cleanCode = dedentCode(rawPlain);
  if (!cleanCode) return null;

  const fence = cleanCode.includes('```') ? '````' : '```';
  const lang = detected.language || '';
  const fencedBlock = `${fence}${lang}\n${cleanCode}\n${fence}`;

  const leadingSep = before.length > 0 && !before.endsWith('\n') ? '\n' : '';
  const trailingSep = after.length > 0 && !after.startsWith('\n') ? '\n' : '';
  const inserted = `${leadingSep}${fencedBlock}${trailingSep}`;

  const nextValue = `${before}${inserted}${after}`;
  const nextCursorPos = before.length + leadingSep.length + fencedBlock.length;
  return { nextValue, nextCursorPos, language: lang };
}
