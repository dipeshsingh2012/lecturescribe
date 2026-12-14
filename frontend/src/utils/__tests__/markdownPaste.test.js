import { describe, it, expect, vi } from 'vitest';
import {
  htmlToMarkdown,
  extractMarkdownFromClipboard,
  applyMarkdownPaste,
} from '../markdownPaste';

function makeClipboard(html, plain = '') {
  return {
    getData: (type) => {
      if (type === 'text/html') return html;
      if (type === 'text/plain') return plain;
      return '';
    },
  };
}

describe('markdownPaste', () => {
  it('converts Word HTML headings, paragraphs, bold, lists, and tables to GFM Markdown', () => {
    const wordHtml = `
      <html><head><style>.MsoNormal{font-size:11pt;}</style></head><body>
      <p class="MsoTitle">Assignment: Operation WattWatch</p>
      <p class="MsoHeading2">Task 1 | Know your data</p>
      <p class="MsoNormal">Vidyapura has <b>4,000</b> smart-metered households.</p>
      <table>
        <tr><th>Part</th><th>Instructions</th></tr>
        <tr><td><strong>1a</strong></td><td>Report raw shape &amp; <code>hh_id</code>.</td></tr>
        <tr><td><strong>1b</strong></td><td>Find threshold on <i>monthly_kwh</i>.</td></tr>
      </table>
      <ul>
        <li>First item</li>
        <li>Second item with <a href="https://example.com/lms">LMS link</a></li>
      </ul>
      </body></html>
    `;

    const md = htmlToMarkdown(wordHtml);
    expect(md).toContain('# Assignment: Operation WattWatch');
    expect(md).toContain('## Task 1 | Know your data');
    expect(md).toContain('Vidyapura has **4,000** smart-metered households.');
    expect(md).toContain('| Part | Instructions |');
    expect(md).toContain('| --- | --- |');
    expect(md).toContain('| **1a** | Report raw shape & `hh_id`. |');
    expect(md).toContain('| **1b** | Find threshold on *monthly_kwh*. |');
    expect(md).toContain('- First item');
    expect(md).toContain('- Second item with [LMS link](https://example.com/lms)');
  });

  it('strips unsafe javascript: links and script/style tags', () => {
    const html = '<script>alert(1)</script><p><a href="javascript:alert(2)">Click</a></p>';
    const md = htmlToMarkdown(html);
    expect(md).toBe('Click');
    expect(md).not.toContain('javascript:');
    expect(md).not.toContain('alert');
  });

  it('returns null for plain-text pastes or already-formatted Markdown from code editors', () => {
    expect(extractMarkdownFromClipboard(makeClipboard('', 'plain text'))).toBeNull();
    expect(
      extractMarkdownFromClipboard(
        makeClipboard('<div><span># Existing Heading</span></div>', '# Existing Heading\n\nBody')
      )
    ).toBeNull();
  });

  it('splices converted Markdown at the current textarea selection without clobbering surrounding text', () => {
    const onChange = vi.fn();
    const preventDefault = vi.fn();
    const event = {
      clipboardData: makeClipboard('<h2>Tasks</h2><p>Solve <strong>1a</strong>.</p>', 'Tasks\nSolve 1a.'),
      preventDefault,
      currentTarget: {
        selectionStart: 6,
        selectionEnd: 11,
        setSelectionRange: vi.fn(),
      },
    };

    const handled = applyMarkdownPaste(event, 'Intro [SEL] Outro', onChange);
    expect(handled).toBe(true);
    expect(preventDefault).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith('Intro ## Tasks\n\nSolve **1a**. Outro');
  });

  it('leaves plain-text paste untouched when clipboard has no rich HTML', () => {
    const onChange = vi.fn();
    const preventDefault = vi.fn();
    const event = {
      clipboardData: makeClipboard('', 'hello world'),
      preventDefault,
      currentTarget: { selectionStart: 0, selectionEnd: 0 },
    };

    const handled = applyMarkdownPaste(event, '', onChange);
    expect(handled).toBe(false);
    expect(preventDefault).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
  });
});
