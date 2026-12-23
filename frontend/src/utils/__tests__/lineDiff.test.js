import { describe, it, expect } from 'vitest';
import { computeLineDiff, summarizeDiffStats } from '../lineDiff';

describe('lineDiff utility', () => {
  it('computes unified line additions, removals, and unchanged lines', () => {
    const oldSrc = 'import numpy as np\nx = [1, 2, 3]\nprint(x)';
    const newSrc = 'import numpy as np\nx = np.array([1, 2, 3])\nprint(x.mean())';
    const diff = computeLineDiff(oldSrc, newSrc);
    const stats = summarizeDiffStats(diff);

    expect(diff[0]).toEqual({ type: 'same', text: 'import numpy as np' });
    expect(stats).toEqual({ added: 2, removed: 2 });
    expect(diff.some((r) => r.type === 'remove' && r.text === 'x = [1, 2, 3]')).toBe(true);
    expect(diff.some((r) => r.type === 'add' && r.text === 'x = np.array([1, 2, 3])')).toBe(true);
  });
});
