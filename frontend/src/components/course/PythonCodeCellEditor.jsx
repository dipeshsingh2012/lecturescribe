import React, { useState, useRef, useMemo, useEffect } from 'react';
import { Box, Paper, Typography } from '@mui/material';
import {
  API_CATALOG_BY_TYPE,
  inferNotebookTypes,
  resolveExpressionType,
  findActiveCallSignature
} from '../../utils/pythonApiDocs';

const PYTHON_KEYWORDS = [
  'False', 'None', 'True', 'and', 'as', 'assert', 'async', 'await',
  'break', 'class', 'continue', 'def', 'del', 'elif', 'else', 'except',
  'finally', 'for', 'from', 'global', 'if', 'import', 'in', 'is',
  'lambda', 'nonlocal', 'not', 'or', 'pass', 'raise', 'return', 'try',
  'while', 'with', 'yield'
];

const PYTHON_BUILTINS = [
  'abs', 'all', 'any', 'bool', 'dict', 'enumerate', 'filter', 'float',
  'format', 'help', 'input', 'int', 'isinstance', 'len', 'list', 'map',
  'max', 'min', 'open', 'print', 'range', 'round', 'set', 'sorted',
  'str', 'sum', 'tuple', 'type', 'zip'
];

const DS_SNIPPETS = [
  { name: 'import numpy as np', sig: '', doc: 'Import NumPy with standard alias np', kind: 'snippet' },
  { name: 'import pandas as pd', sig: '', doc: 'Import Pandas with standard alias pd', kind: 'snippet' },
  { name: 'import matplotlib.pyplot as plt', sig: '', doc: 'Import Matplotlib pyplot as plt', kind: 'snippet' },
  { name: 'import seaborn as sns', sig: '', doc: 'Import Seaborn as sns', kind: 'snippet' },
  { name: 'pd.read_csv', sig: "(filepath_or_buffer, sep=',')", doc: 'Read a CSV file into a pandas DataFrame.', kind: 'method' },
  { name: 'pd.DataFrame', sig: '(data=None, columns=None)', doc: 'Create a 2D labeled pandas DataFrame.', kind: 'class' },
  { name: 'pd.Series', sig: '(data=None, name=None)', doc: 'Create a 1D labeled pandas Series.', kind: 'class' },
  { name: 'pd.concat', sig: '(objs, axis=0, ignore_index=False)', doc: 'Concatenate pandas objects along an axis.', kind: 'method' },
  { name: 'pd.merge', sig: '(left, right, how="inner", on=None)', doc: 'Merge two DataFrames with a SQL-style join.', kind: 'method' },
  { name: 'pd.pivot_table', sig: '(data, values=None, index=None, columns=None)', doc: 'Create a pivot table from a DataFrame.', kind: 'method' },
  { name: 'pd.to_datetime', sig: '(arg, errors="raise", format=None)', doc: 'Convert argument to datetime.', kind: 'method' },
  { name: 'np.array', sig: '(object, dtype=None)', doc: 'Create a NumPy ndarray.', kind: 'method' },
  { name: 'np.linspace', sig: '(start, stop, num=50)', doc: 'Return evenly spaced numbers over an interval.', kind: 'method' },
  { name: 'plt.figure', sig: '(figsize=None, dpi=None)', doc: 'Create a new Matplotlib figure.', kind: 'method' },
  { name: 'plt.plot', sig: '(*args, label=None)', doc: 'Plot y versus x as lines/markers.', kind: 'method' },
  { name: 'plt.scatter', sig: '(x, y, s=None, c=None)', doc: 'Create a scatter plot.', kind: 'method' },
  { name: 'plt.title', sig: '(label)', doc: 'Set plot title.', kind: 'method' },
  { name: 'plt.xlabel', sig: '(xlabel)', doc: 'Set x-axis label.', kind: 'method' },
  { name: 'plt.ylabel', sig: '(ylabel)', doc: 'Set y-axis label.', kind: 'method' },
  { name: 'plt.show', sig: '()', doc: 'Display all open figures.', kind: 'method' },
  { name: 'sns.scatterplot', sig: '(data=None, x=None, y=None, hue=None)', doc: 'Draw a Seaborn scatter plot.', kind: 'method' },
  { name: 'sns.heatmap', sig: '(data, annot=False, cmap=None)', doc: 'Plot rectangular data as a heatmap.', kind: 'method' },
  { name: 'train_test_split', sig: '(X, y, test_size=0.2, random_state=42)', doc: 'Split arrays or DataFrames into random train and test subsets.', kind: 'method' }
];

const KEYWORD_SET = new Set(PYTHON_KEYWORDS);
const BUILTIN_SET = new Set(PYTHON_BUILTINS);

const TOKEN_RE = /("""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|#[^\n]*|^\s*(?:%%|%|!)[^\n]*|@[A-Za-z_]\w*|\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b|\b[A-Za-z_]\w*\b)/gm;

function tokenizePython(code) {
  const src = String(code || '');
  const parts = [];
  let lastIndex = 0;
  TOKEN_RE.lastIndex = 0;
  let match;

  while ((match = TOKEN_RE.exec(src)) !== null) {
    if (match.index > lastIndex) {
      parts.push({ type: 'plain', text: src.slice(lastIndex, match.index) });
    }
    const tok = match[0];
    let type = 'plain';
    if (tok.startsWith('#')) {
      type = 'comment';
    } else if (tok.startsWith('"""') || tok.startsWith("'''") || tok.startsWith('"') || tok.startsWith("'")) {
      type = 'string';
    } else if (/^\s*(?:%%|%|!)/.test(tok)) {
      type = 'magic';
    } else if (tok.startsWith('@')) {
      type = 'decorator';
    } else if (/^\d/.test(tok)) {
      type = 'number';
    } else if (KEYWORD_SET.has(tok)) {
      type = 'keyword';
    } else if (BUILTIN_SET.has(tok)) {
      type = 'builtin';
    } else if (src[TOKEN_RE.lastIndex] === '(') {
      type = 'call';
    }
    parts.push({ type, text: tok });
    lastIndex = TOKEN_RE.lastIndex;
  }
  if (lastIndex < src.length) {
    parts.push({ type: 'plain', text: src.slice(lastIndex) });
  }
  return parts;
}

const TOKEN_COLORS = {
  plain: '#e8eaed',
  comment: '#6a9955',
  string: '#ce9178',
  magic: '#c586c0',
  decorator: '#dcdcaa',
  number: '#b5cea8',
  keyword: '#c586c0',
  builtin: '#4ec9b0',
  call: '#dcdcaa'
};

function extractNotebookSymbols(allCode = '') {
  const symbols = new Set();
  const lines = String(allCode || '').split('\n');
  for (const line of lines) {
    const defMatch = line.match(/^\s*(?:def|class)\s+([A-Za-z_]\w*)/);
    if (defMatch) symbols.add(defMatch[1]);
    const asMatch = line.match(/\bimport\s+[\w.,\s]+\s+as\s+([A-Za-z_]\w*)/);
    if (asMatch) symbols.add(asMatch[1]);
    const assignMatch = line.match(/^\s*([A-Za-z_]\w*)\s*=/);
    if (assignMatch) symbols.add(assignMatch[1]);
  }
  return Array.from(symbols);
}

export default function PythonCodeCellEditor({
  value = '',
  onChange,
  onRunCell,
  workspaceFiles = [],
  allNotebookCode = '',
  colabDark = false,
  compact = false,
  placeholder = 'Write Python code here... (Shift+Enter or Ctrl+Enter to run)'
}) {
  const textareaRef = useRef(null);
  const preRef = useRef(null);
  const [acItems, setAcItems] = useState([]);
  const [acIndex, setAcIndex] = useState(0);
  const [acPrefixRange, setAcPrefixRange] = useState(null);
  const [signatureHelp, setSignatureHelp] = useState(null);

  const lineCount = Math.max(colabDark ? 2 : 5, String(value || '').split('\n').length + (colabDark ? 0 : 1));
  const totalLines = Math.max(1, String(value || '').split('\n').length);

  const tokens = useMemo(() => tokenizePython(value), [value]);
  const combinedCode = useMemo(() => `${allNotebookCode || ''}\n${value || ''}`, [allNotebookCode, value]);
  const notebookSymbols = useMemo(() => extractNotebookSymbols(combinedCode), [combinedCode]);
  const varTypes = useMemo(() => inferNotebookTypes(combinedCode), [combinedCode]);

  const workspaceColumns = useMemo(() => {
    const cols = [];
    for (const f of workspaceFiles || []) {
      if (Array.isArray(f.columns)) {
        for (const col of f.columns) {
          cols.push({
            name: col,
            sig: '',
            doc: `Column from ${f.filename || 'workspace dataset'}`,
            kind: 'column'
          });
        }
      }
    }
    return cols;
  }, [workspaceFiles]);

  const completionPool = useMemo(() => {
    const seen = new Set();
    const out = [];
    const pushItem = (item) => {
      const obj = typeof item === 'string' ? { name: item, sig: '', doc: '', kind: 'symbol' } : item;
      if (!obj.name || seen.has(obj.name)) return;
      seen.add(obj.name);
      out.push(obj);
    };

    for (const sym of notebookSymbols) {
      const inferred = varTypes[sym];
      pushItem({ name: sym, sig: '', doc: inferred ? `Notebook variable (${inferred})` : 'Notebook symbol', kind: 'var' });
    }
    for (const snip of DS_SNIPPETS) pushItem(snip);
    for (const kw of PYTHON_KEYWORDS) pushItem({ name: kw, sig: '', doc: 'Python keyword', kind: 'keyword' });
    for (const bi of PYTHON_BUILTINS) pushItem({ name: bi, sig: '', doc: 'Python built-in', kind: 'builtin' });
    for (const f of workspaceFiles || []) {
      if (f.filename) pushItem({ name: `'${f.filename}'`, sig: '', doc: 'Workspace file', kind: 'file' });
      if (Array.isArray(f.columns)) {
        for (const col of f.columns) {
          pushItem({ name: `'${col}'`, sig: '', doc: `Column in ${f.filename || 'dataset'}`, kind: 'column' });
        }
      }
    }
    return out;
  }, [notebookSymbols, varTypes, workspaceFiles]);

  const syncScroll = () => {
    if (textareaRef.current && preRef.current) {
      preRef.current.scrollTop = textareaRef.current.scrollTop;
      preRef.current.scrollLeft = textareaRef.current.scrollLeft;
    }
  };

  const updateSignatureHelp = (text, caretPos) => {
    const sig = findActiveCallSignature(text, caretPos, varTypes);
    setSignatureHelp(sig);
  };

  const computeSuggestions = (text, caretPos, forceOpen = false) => {
    const before = text.slice(0, caretPos);
    updateSignatureHelp(text, caretPos);

    // 1. DataFrame column completion inside brackets: df['col or data["col
    const colBracketMatch = before.match(/([A-Za-z_]\w*)\s*\[\s*(['"])([^'"]*)$/);
    if (colBracketMatch && workspaceColumns.length > 0) {
      const partialCol = (colBracketMatch[3] || '').toLowerCase();
      const matches = workspaceColumns
        .filter((c) => c.name.toLowerCase().includes(partialCol))
        .slice(0, 10);
      if (matches.length > 0) {
        setAcItems(matches);
        setAcIndex(0);
        setAcPrefixRange({ start: caretPos - (colBracketMatch[3] || '').length, end: caretPos });
        return;
      }
    }

    // 2. Dot-member completion (supports df., data., df['A']., df['A'].str., df.groupby('A')., pd., np., plt., sns.)
    const memberMatch = before.match(/([A-Za-z_][\w\[\]'"().]*)\.([A-Za-z_]\w*)?$/);
    if (memberMatch) {
      const rawExpr = memberMatch[1];
      const partial = (memberMatch[2] || '').toLowerCase();
      const exprType = resolveExpressionType(rawExpr, varTypes);
      const catalog = exprType ? (API_CATALOG_BY_TYPE[exprType] || []) : [];
      const matches = catalog
        .filter((m) => m.name.toLowerCase().startsWith(partial))
        .slice(0, 12);
      if (matches.length > 0) {
        setAcItems(matches);
        setAcIndex(0);
        setAcPrefixRange({ start: caretPos - (memberMatch[2] || '').length, end: caretPos });
        return;
      }
    }

    // 3. General identifier / snippet completion
    const wordMatch = before.match(/([A-Za-z_]\w*)$/);
    if (wordMatch && (forceOpen || wordMatch[1].length >= 2)) {
      const prefix = wordMatch[1].toLowerCase();
      const matches = completionPool
        .filter((item) => item.name.toLowerCase().startsWith(prefix) && item.name.toLowerCase() !== prefix)
        .slice(0, 10);
      if (matches.length > 0) {
        setAcItems(matches);
        setAcIndex(0);
        setAcPrefixRange({ start: caretPos - wordMatch[1].length, end: caretPos });
        return;
      }
    } else if (forceOpen) {
      const matches = completionPool.slice(0, 10);
      if (matches.length > 0) {
        setAcItems(matches);
        setAcIndex(0);
        setAcPrefixRange({ start: caretPos, end: caretPos });
        return;
      }
    }

    setAcItems([]);
    setAcPrefixRange(null);
  };

  const acceptSuggestion = (item) => {
    const insertText = typeof item === 'string' ? item : item?.name;
    if (!insertText || !acPrefixRange) return;
    const nextVal = value.slice(0, acPrefixRange.start) + insertText + value.slice(acPrefixRange.end);
    onChange(nextVal);
    const nextCaret = acPrefixRange.start + insertText.length;
    setAcItems([]);
    setAcPrefixRange(null);
    updateSignatureHelp(nextVal, nextCaret);
    requestAnimationFrame(() => {
      if (textareaRef.current) {
        textareaRef.current.selectionStart = nextCaret;
        textareaRef.current.selectionEnd = nextCaret;
      }
    });
  };

  const fontSize = compact ? '0.86rem' : '0.94rem';
  const lineHeight = 1.65;
  const minHeight = colabDark ? '52px' : (compact ? '96px' : '130px');

  // Auto-grow textarea to match content height so code cells never spawn an inner vertical scrollbar,
  // while preserving scrollTop of the enclosing notebook canvas so focused cells never jerk on edit.
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    const scroller = el.closest?.('[data-testid="lecturescribe-notebook-canvas"]');
    const savedScroll = scroller ? scroller.scrollTop : null;
    el.style.height = 'auto';
    if (el.scrollHeight > 0) {
      el.style.height = `${el.scrollHeight}px`;
    }
    if (scroller && savedScroll !== null && scroller.scrollTop !== savedScroll) {
      scroller.scrollTop = savedScroll;
    }
  }, [value, compact, colabDark]);

  return (
    <Box sx={{ position: 'relative', flex: 1, display: 'flex', minWidth: 0 }}>
      {/* Line numbers gutter */}
      <Box
        data-testid="python-line-gutter"
        aria-hidden="true"
        sx={{
          pr: 1.25,
          mr: 1,
          borderRight: '1px solid rgba(148, 163, 184, 0.2)',
          color: '#64748b',
          fontFamily: 'Consolas, Monaco, "Courier New", monospace',
          fontSize,
          lineHeight,
          textAlign: 'right',
          userSelect: 'none',
          minWidth: 24,
          flexShrink: 0
        }}
      >
        {Array.from({ length: totalLines }, (_, i) => (
          <div key={i + 1}>{i + 1}</div>
        ))}
      </Box>

      {/* Syntax highlight layer + transparent editable textarea */}
      <Box sx={{ position: 'relative', flex: 1, minWidth: 0 }}>
        <pre
          ref={preRef}
          aria-hidden="true"
          data-testid="python-syntax-highlight"
          style={{
            position: 'absolute',
            inset: 0,
            margin: 0,
            padding: 0,
            pointerEvents: 'none',
            overflow: 'hidden',
            whiteSpace: 'pre-wrap',
            wordWrap: 'break-word',
            fontFamily: 'Consolas, Monaco, "Courier New", monospace',
            fontSize,
            lineHeight,
            color: '#e8eaed'
          }}
        >
          {tokens.map((tok, i) => (
            <span key={i} style={{ color: TOKEN_COLORS[tok.type] || '#e8eaed' }}>
              {tok.text}
            </span>
          ))}
          {value.endsWith('\n') ? '\n' : ''}
        </pre>

        <textarea
          ref={textareaRef}
          value={value}
          onChange={(e) => {
            const nextVal = e.target.value;
            onChange(nextVal);
            computeSuggestions(nextVal, e.target.selectionStart ?? nextVal.length, false);
          }}
          onScroll={syncScroll}
          onClick={(e) => {
            updateSignatureHelp(value, e.target.selectionStart ?? value.length);
          }}
          onKeyUp={(e) => {
            if (e.key === 'ArrowLeft' || e.key === 'ArrowRight' || e.key === '(' || e.key === ')' || e.key === ',') {
              updateSignatureHelp(value, e.target.selectionStart ?? value.length);
            }
          }}
          onBlur={() => {
            setTimeout(() => {
              setAcItems([]);
              setSignatureHelp(null);
            }, 120);
          }}
          onKeyDown={(e) => {
            if (acItems.length > 0) {
              if (e.key === 'ArrowDown') {
                e.preventDefault();
                setAcIndex((prev) => (prev + 1) % acItems.length);
                return;
              }
              if (e.key === 'ArrowUp') {
                e.preventDefault();
                setAcIndex((prev) => (prev - 1 + acItems.length) % acItems.length);
                return;
              }
              if (e.key === 'Escape') {
                e.preventDefault();
                setAcItems([]);
                return;
              }
              if ((e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey))) {
                e.preventDefault();
                acceptSuggestion(acItems[acIndex] || acItems[0]);
                return;
              }
            }

            if (e.key === ' ' && (e.ctrlKey || e.metaKey)) {
              e.preventDefault();
              const rawCaret = e.target.selectionStart;
              const caret =
                document.activeElement !== e.target &&
                rawCaret === 0 &&
                e.target.selectionEnd === 0 &&
                value.length > 0
                  ? value.length
                  : (rawCaret ?? value.length);
              computeSuggestions(value, caret, true);
              return;
            }

            if ((e.ctrlKey || e.metaKey) && (e.key === '/' || e.code === 'Slash')) {
              e.preventDefault();
              const el = e.target;
              const start = el.selectionStart ?? value.length;
              const end = el.selectionEnd ?? start;
              const effectiveEnd = end > start && value[end - 1] === '\n' ? end - 1 : end;
              const blockStart = value.lastIndexOf('\n', Math.max(0, start - 1)) + 1;
              const nextNl = value.indexOf('\n', effectiveEnd);
              const blockEnd = nextNl === -1 ? value.length : nextNl;

              const lines = value.slice(blockStart, blockEnd).split('\n');
              const nonEmpty = lines.filter((l) => l.trim().length > 0);
              const allCommented = nonEmpty.length > 0 && nonEmpty.every((l) => /^\s*#/.test(l));

              let firstLineDelta = 0;
              let totalDelta = 0;
              const updatedLines = lines.map((line, i) => {
                let nextLine = line;
                if (allCommented) {
                  nextLine = line.replace(/^(\s*)# ?/, '$1');
                } else if (line.trim().length > 0 || lines.length === 1) {
                  const minIndent = nonEmpty.length > 0
                    ? Math.min(...nonEmpty.map((l) => (l.match(/^\s*/)?.[0].length ?? 0)))
                    : 0;
                  nextLine = line.slice(0, minIndent) + '# ' + line.slice(minIndent);
                }
                const delta = nextLine.length - line.length;
                if (i === 0) firstLineDelta = delta;
                totalDelta += delta;
                return nextLine;
              });

              const updated = value.slice(0, blockStart) + updatedLines.join('\n') + value.slice(blockEnd);
              onChange(updated);
              const nextStart = Math.max(blockStart, start + firstLineDelta);
              const nextEnd = Math.max(nextStart, end + totalDelta);
              requestAnimationFrame(() => {
                if (textareaRef.current) {
                  textareaRef.current.selectionStart = nextStart;
                  textareaRef.current.selectionEnd = nextEnd;
                }
              });
              return;
            }

            if (e.key === 'Enter' && (e.shiftKey || e.ctrlKey || e.metaKey)) {
              e.preventDefault();
              setAcItems([]);
              if (onRunCell) onRunCell();
            } else if (e.key === 'Tab') {
              e.preventDefault();
              const el = e.target;
              const start = el.selectionStart ?? value.length;
              const end = el.selectionEnd ?? value.length;
              const isMultiLine = value.slice(start, end).includes('\n');
              if (isMultiLine || e.shiftKey) {
                const effectiveEnd = end > start && value[end - 1] === '\n' ? end - 1 : end;
                const blockStart = value.lastIndexOf('\n', Math.max(0, start - 1)) + 1;
                const nextNl = value.indexOf('\n', effectiveEnd);
                const blockEnd = nextNl === -1 ? value.length : nextNl;
                const lines = value.slice(blockStart, blockEnd).split('\n');
                let firstDelta = 0;
                let totalDelta = 0;
                const updatedLines = lines.map((line, i) => {
                  const nextLine = e.shiftKey ? line.replace(/^ {1,4}|\t/, '') : `    ${line}`;
                  const delta = nextLine.length - line.length;
                  if (i === 0) firstDelta = delta;
                  totalDelta += delta;
                  return nextLine;
                });
                const updated = value.slice(0, blockStart) + updatedLines.join('\n') + value.slice(blockEnd);
                onChange(updated);
                const nextStart = Math.max(blockStart, start + firstDelta);
                const nextEnd = Math.max(nextStart, end + totalDelta);
                requestAnimationFrame(() => {
                  if (textareaRef.current) {
                    textareaRef.current.selectionStart = nextStart;
                    textareaRef.current.selectionEnd = nextEnd;
                  }
                });
              } else {
                const updated = value.slice(0, start) + '    ' + value.slice(end);
                onChange(updated);
                requestAnimationFrame(() => {
                  if (textareaRef.current) {
                    textareaRef.current.selectionStart = start + 4;
                    textareaRef.current.selectionEnd = start + 4;
                  }
                });
              }
            }
          }}
          rows={lineCount}
          spellCheck={false}
          placeholder={placeholder}
          style={{
            position: 'relative',
            width: '100%',
            minHeight,
            margin: 0,
            padding: 0,
            background: 'transparent',
            color: 'transparent',
            caretColor: '#e8eaed',
            border: 'none',
            outline: 'none',
            resize: 'none',
            overflow: 'hidden',
            fontFamily: 'Consolas, Monaco, "Courier New", monospace',
            fontSize,
            lineHeight
          }}
        />

        {signatureHelp && (
          <Paper
            elevation={4}
            data-testid="python-signature-help"
            sx={{
              position: 'absolute',
              left: 0,
              bottom: '100%',
              mb: 0.5,
              zIndex: 25,
              maxWidth: 560,
              px: 1.25,
              py: 0.75,
              bgcolor: '#0f172a',
              border: '1px solid #475569',
              borderRadius: 1.5
            }}
          >
            <Typography
              variant="caption"
              sx={{
                display: 'block',
                fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                color: '#93c5fd',
                fontSize: '0.74rem',
                fontWeight: 700
              }}
            >
              {signatureHelp.owner}.{signatureHelp.name}
              <span style={{ color: '#e2e8f0', fontWeight: 400 }}>{signatureHelp.sig}</span>
            </Typography>
            {signatureHelp.doc && (
              <Typography variant="caption" sx={{ display: 'block', color: '#cbd5e1', fontSize: '0.72rem', mt: 0.25 }}>
                {signatureHelp.doc}
              </Typography>
            )}
          </Paper>
        )}

        {acItems.length > 0 && (
          <Paper
            elevation={6}
            data-testid="python-autocomplete-menu"
            sx={{
              position: 'absolute',
              left: 0,
              top: '100%',
              mt: 0.5,
              zIndex: 20,
              minWidth: 300,
              maxWidth: 520,
              bgcolor: '#1e293b',
              border: '1px solid #475569',
              borderRadius: 1.5,
              overflow: 'hidden'
            }}
          >
            <Box sx={{ maxHeight: 220, overflowY: 'auto', py: 0.4 }}>
              {acItems.map((item, idx) => (
                <Box
                  key={item.name}
                  onMouseDown={(ev) => {
                    ev.preventDefault();
                    acceptSuggestion(item);
                  }}
                  sx={{
                    px: 1.25,
                    py: 0.45,
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'baseline',
                    justifyContent: 'space-between',
                    gap: 1.25,
                    bgcolor: idx === acIndex ? 'rgba(59, 130, 246, 0.28)' : 'transparent',
                    '&:hover': { bgcolor: 'rgba(59, 130, 246, 0.18)' }
                  }}
                >
                  <Typography
                    variant="caption"
                    sx={{
                      fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                      color: '#e2e8f0',
                      fontSize: '0.76rem',
                      fontWeight: 600,
                      whiteSpace: 'nowrap'
                    }}
                  >
                    {item.name}
                    {item.sig && (
                      <span style={{ color: '#94a3b8', fontWeight: 400 }}>
                        {item.sig.length > 38 ? `${item.sig.slice(0, 35)}...)` : item.sig}
                      </span>
                    )}
                  </Typography>
                  {item.kind && (
                    <Typography
                      variant="caption"
                      sx={{
                        color: '#64748b',
                        fontSize: '0.66rem',
                        textTransform: 'uppercase',
                        letterSpacing: 0.4,
                        flexShrink: 0
                      }}
                    >
                      {item.kind}
                    </Typography>
                  )}
                </Box>
              ))}
            </Box>
            {acItems[acIndex]?.doc && (
              <Box
                sx={{
                  px: 1.25,
                  py: 0.6,
                  borderTop: '1px solid #334155',
                  bgcolor: '#0f172a'
                }}
              >
                <Typography variant="caption" sx={{ color: '#cbd5e1', fontSize: '0.72rem', lineHeight: 1.4, display: 'block' }}>
                  {acItems[acIndex].doc}
                </Typography>
              </Box>
            )}
          </Paper>
        )}
      </Box>
    </Box>
  );
}
