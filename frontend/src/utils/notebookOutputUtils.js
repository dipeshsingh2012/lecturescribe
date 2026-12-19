/**
 * Terminal-compatible carriage-return collapsing and plain-text extraction
 * for Jupyter/Colab cell outputs (e.g., tqdm progress bars).
 */

export function collapseCarriageReturns(text) {
  const raw = String(text || '');
  if (!raw.includes('\r')) return raw;
  const normalized = raw.replace(/\r\n/g, '\n');
  return normalized
    .split('\n')
    .map((line) => {
      if (!line.includes('\r')) return line;
      const parts = line.split('\r').filter((p) => p.length > 0);
      return parts.length > 0 ? parts[parts.length - 1] : '';
    })
    .join('\n');
}

export function extractCellOutputText(outputs = []) {
  if (!Array.isArray(outputs) || outputs.length === 0) return '';
  const parts = [];
  for (const out of outputs) {
    if (!out || typeof out !== 'object') continue;
    if (out.output_type === 'stream') {
      const txt = Array.isArray(out.text) ? out.text.join('') : String(out.text || '');
      const clean = collapseCarriageReturns(txt).trim();
      if (clean) parts.push(clean);
    } else if (out.output_type === 'display_data' || out.output_type === 'execute_result') {
      const data = out.data || {};
      if (data['text/plain']) {
        const plain = Array.isArray(data['text/plain']) ? data['text/plain'].join('') : String(data['text/plain']);
        if (plain.trim()) parts.push(plain.trim());
      } else if (data['image/png']) {
        parts.push('[Image output]');
      }
    } else if (out.output_type === 'error') {
      const tb = Array.isArray(out.traceback)
        ? out.traceback.join('\n')
        : `${out.ename || 'Error'}: ${out.evalue || ''}`;
      if (tb.trim()) parts.push(tb.trim());
    }
  }
  return parts.join('\n\n');
}

export function buildFullscreenOutputUrl(cellIdx) {
  try {
    const url = new URL(window.location.href);
    url.searchParams.set('outputCell', String(cellIdx));
    return url.toString();
  } catch {
    return `?outputCell=${cellIdx}`;
  }
}
