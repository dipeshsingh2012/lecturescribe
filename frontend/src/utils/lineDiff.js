/**
 * Zero-dependency LCS line diff for inline Colab-style cell diffs.
 */

export function computeLineDiff(oldText = '', newText = '') {
  const a = String(oldText || '').split('\n');
  const b = String(newText || '').split('\n');
  const n = a.length;
  const m = b.length;

  // Guard against very large cells: fall back to clean block replace
  if (n * m > 250000) {
    return [
      ...a.map((text) => ({ type: 'remove', text })),
      ...b.map((text) => ({ type: 'add', text }))
    ];
  }

  const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      if (a[i] === b[j]) {
        dp[i][j] = dp[i + 1][j + 1] + 1;
      } else {
        dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1];
      }
    }
  }

  const diff = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      diff.push({ type: 'same', text: a[i] });
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      diff.push({ type: 'remove', text: a[i] });
      i += 1;
    } else {
      diff.push({ type: 'add', text: b[j] });
      j += 1;
    }
  }
  while (i < n) {
    diff.push({ type: 'remove', text: a[i] });
    i += 1;
  }
  while (j < m) {
    diff.push({ type: 'add', text: b[j] });
    j += 1;
  }
  return diff;
}

export function summarizeDiffStats(diffLines = []) {
  let added = 0;
  let removed = 0;
  for (const row of diffLines) {
    if (row.type === 'add') added += 1;
    else if (row.type === 'remove') removed += 1;
  }
  return { added, removed };
}
