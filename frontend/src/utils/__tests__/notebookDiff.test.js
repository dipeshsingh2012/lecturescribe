import { describe, it, expect } from 'vitest';
import { computeNotebookCellDiff } from '../notebookDiff';

describe('computeNotebookCellDiff', () => {
  it('detects unchanged, modified, added, and removed cells by stable ID', () => {
    const before = [
      { id: 'c1', cell_type: 'code', source: 'import pandas as pd\nprint(1)' },
      { id: 'c2', cell_type: 'code', source: 'x = 1\nprint(x)' },
      { id: 'c3', cell_type: 'markdown', source: '## Duplicate header' },
    ];
    const after = [
      { id: 'c1', cell_type: 'code', source: 'import pandas as pd\nprint(1)' },
      { id: 'c2', cell_type: 'code', source: 'x = 2\nprint(x)\nprint(x * 2)' },
      { id: 'c4', cell_type: 'code', source: 'from scipy import stats\nprint("ANOVA")' },
    ];

    const diff = computeNotebookCellDiff(before, after);
    expect(diff.summary.hasChanges).toBe(true);
    expect(diff.summary.modifiedCount).toBe(1);
    expect(diff.summary.addedCount).toBe(1);
    expect(diff.summary.removedCount).toBe(1);
    expect(diff.cellChangesById.c1).toBeUndefined();
    expect(diff.cellChangesById.c2.status).toBe('modified');
    expect(diff.cellChangesById.c4.status).toBe('added');
    expect(diff.removedCells).toHaveLength(1);
    expect(diff.removedCells[0].cellId).toBe('c3');
  });

  it('matches edited cells via line similarity even when backend regenerates cell IDs', () => {
    const before = [
      { id: 'old_1', cell_type: 'code', source: 'import numpy as np\na = np.array([1, 2, 3])\nprint(a.mean())' },
    ];
    const after = [
      { id: 'new_99', cell_type: 'code', source: 'import numpy as np\na = np.array([1, 2, 3])\nprint(a.mean(), a.std())' },
    ];

    const diff = computeNotebookCellDiff(before, after);
    expect(diff.summary.modifiedCount).toBe(1);
    expect(diff.summary.addedCount).toBe(0);
    expect(diff.summary.removedCount).toBe(0);
    expect(diff.cellChangesById.new_99.status).toBe('modified');
  });

  it('reports hasChanges=false when notebook is identical', () => {
    const cells = [{ id: 'c1', cell_type: 'markdown', source: '# Title' }];
    const diff = computeNotebookCellDiff(cells, cells);
    expect(diff.summary.hasChanges).toBe(false);
  });
});
