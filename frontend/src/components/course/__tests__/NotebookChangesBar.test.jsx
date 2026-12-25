import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import NotebookChangesBar from '../NotebookChangesBar';

const SAMPLE_DIFF = {
  cellChangesById: {
    c2: { status: 'modified', cellId: 'c2', oldSource: 'x = 1', newSource: 'x = 2', addedLines: 1, removedLines: 1 },
    c4: { status: 'added', cellId: 'c4', oldSource: '', newSource: 'print(42)', addedLines: 1, removedLines: 0 },
  },
  removedCells: [
    {
      cell: { id: 'c3', cell_type: 'code', source: 'old_loader()' },
      cellId: 'c3',
      originalIndex: 2,
      oldSource: 'old_loader()',
      removedLines: 1,
    },
  ],
  summary: {
    addedCount: 1,
    modifiedCount: 1,
    removedCount: 1,
    totalAddedLines: 2,
    totalRemovedLines: 2,
    hasChanges: true,
  },
};

describe('NotebookChangesBar', () => {
  it('renders change counts, line totals, and fires Keep All, Revert All, Toggle Diffs, and Restore Cell', () => {
    const onToggleShowDiffs = vi.fn();
    const onKeepAll = vi.fn();
    const onRevertAll = vi.fn();
    const onRestoreRemovedCell = vi.fn();

    render(
      <NotebookChangesBar
        pendingDiff={SAMPLE_DIFF}
        showDiffs
        onToggleShowDiffs={onToggleShowDiffs}
        onKeepAll={onKeepAll}
        onRevertAll={onRevertAll}
        onRestoreRemovedCell={onRestoreRemovedCell}
      />
    );

    expect(screen.getByTestId('notebook-changes-bar')).toBeInTheDocument();
    expect(screen.getByText('1 modified')).toBeInTheDocument();
    expect(screen.getByText('1 added')).toBeInTheDocument();
    expect(screen.getByText('1 removed')).toBeInTheDocument();
    expect(screen.getByText('+2')).toBeInTheDocument();
    expect(screen.getByText('-2')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Hide Diffs/i }));
    expect(onToggleShowDiffs).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Keep All/i }));
    expect(onKeepAll).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Revert All/i }));
    expect(onRevertAll).toHaveBeenCalledTimes(1);

    // Expand removed cells drawer and click Restore Cell
    fireEvent.click(screen.getByText('1 removed'));
    fireEvent.click(screen.getByRole('button', { name: /Restore Cell/i }));
    expect(onRestoreRemovedCell).toHaveBeenCalledWith(SAMPLE_DIFF.removedCells[0]);
  });
});
