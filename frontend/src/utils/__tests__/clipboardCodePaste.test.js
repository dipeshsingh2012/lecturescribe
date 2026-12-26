import { describe, it, expect } from 'vitest';
import { formatPastedCode } from '../clipboardCodePaste';

function makeClipboard(map) {
  return {
    getData: (type) => map[type] || '',
  };
}

describe('formatPastedCode', () => {
  it('wraps VS Code clipboard snippets using vscode-editor-data mode', () => {
    const cb = makeClipboard({
      'text/plain': '    def add(a, b):\n        return a + b',
      'vscode-editor-data': JSON.stringify({ mode: 'python', version: 1 }),
    });

    const res = formatPastedCode(cb, 'Check this:', 11, 11);
    expect(res).not.toBeNull();
    expect(res.language).toBe('python');
    expect(res.nextValue).toBe('Check this:\n```python\ndef add(a, b):\n    return a + b\n```');
  });

  it('wraps HTML <pre><code class="language-sql"> snippets with detected language', () => {
    const cb = makeClipboard({
      'text/plain': 'SELECT *\nFROM users\nWHERE active = true;',
      'text/html': '<pre><code class="language-sql">SELECT * FROM users</code></pre>',
    });

    const res = formatPastedCode(cb, '', 0, 0);
    expect(res).not.toBeNull();
    expect(res.language).toBe('sql');
    expect(res.nextValue).toBe('```sql\nSELECT *\nFROM users\nWHERE active = true;\n```');
  });

  it('returns null for single-line paste or normal English prose', () => {
    const singleLine = makeClipboard({
      'text/plain': 'df_cleaned',
      'vscode-editor-data': JSON.stringify({ mode: 'python' }),
    });
    expect(formatPastedCode(singleLine, 'Fix ', 4, 4)).toBeNull();

    const prose = makeClipboard({
      'text/plain': 'Please explain the difference between precision and recall.\nAlso give an example from healthcare.',
    });
    expect(formatPastedCode(prose, '', 0, 0)).toBeNull();
  });

  it('does not double-wrap when cursor is already inside an open code fence', () => {
    const cb = makeClipboard({
      'text/plain': 'x = 1\ny = 2',
      'vscode-editor-data': JSON.stringify({ mode: 'python' }),
    });
    const existing = 'Here is code:\n```python\n';
    expect(formatPastedCode(cb, existing, existing.length, existing.length)).toBeNull();
  });

  it('uses a 4-backtick fence when pasted code itself contains triple backticks', () => {
    const cb = makeClipboard({
      'text/plain': 'md = """\n```python\nprint(1)\n```\n"""',
      'vscode-editor-data': JSON.stringify({ mode: 'python' }),
    });
    const res = formatPastedCode(cb, '', 0, 0);
    expect(res).not.toBeNull();
    expect(res.nextValue.startsWith('````python\n')).toBe(true);
    expect(res.nextValue.endsWith('\n````')).toBe(true);
  });

  it('detects multi-line plain-text Python code via heuristic and dedents cleanly', () => {
    const cb = makeClipboard({
      'text/plain': '      import pandas as pd\n      df = pd.read_csv("data.csv")\n      print(df.head())',
    });
    const res = formatPastedCode(cb, '', 0, 0);
    expect(res).not.toBeNull();
    expect(res.language).toBe('python');
    expect(res.nextValue).toBe('```python\nimport pandas as pd\ndf = pd.read_csv("data.csv")\nprint(df.head())\n```');
  });
});
