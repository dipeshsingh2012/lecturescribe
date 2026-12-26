import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import NotebookRevisionsModal from '../NotebookRevisionsModal';

const SAMPLE_REVISIONS = [
  {
    version: 1,
    revision_id: 'rev_1',
    label: 'Working Task 1 & 2',
    source: 'manual',
    cell_count: 2,
    created_at: '2026-12-23T17:00:00Z',
    cells: [
      { id: 'c1', cell_type: 'markdown', source: '## Task 1' },
      { id: 'c2', cell_type: 'code', source: 'print("task1")' },
    ],
  },
  {
    version: 2,
    revision_id: 'rev_2',
    label: 'Auto: Before AI Edit',
    source: 'agent_auto',
    cell_count: 1,
    created_at: '2026-12-23T17:10:00Z',
    cells: [{ id: 'c1', cell_type: 'markdown', source: '## Task 1 Updated' }],
  },
];

describe('NotebookRevisionsModal', () => {
  it('renders revisions, shows diff against current notebook, and fires Save Checkpoint & Restore', async () => {
    const onSaveCheckpoint = vi.fn().mockResolvedValue({ revision_id: 'rev_3', version: 3 });
    const onRestoreRevision = vi.fn();
    const onRestoreAndRunAll = vi.fn();

    render(
      <NotebookRevisionsModal
        open
        revisions={SAMPLE_REVISIONS}
        currentCells={[{ id: 'c1', cell_type: 'markdown', source: '## Broken' }]}
        onClose={vi.fn()}
        onSaveCheckpoint={onSaveCheckpoint}
        onRestoreRevision={onRestoreRevision}
        onRestoreAndRunAll={onRestoreAndRunAll}
      />
    );

    expect(screen.getByText(/Notebook Revision History \(2\)/i)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('revision-item-v1'));
    expect(screen.getByText(/Diff: Current Notebook → v1/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Restore v1/i }));
    expect(onRestoreRevision).toHaveBeenCalledWith('rev_1');

    fireEvent.click(screen.getByRole('button', { name: /Restore & Run All/i }));
    expect(onRestoreAndRunAll).toHaveBeenCalledWith('rev_1');

    fireEvent.change(screen.getByLabelText('Checkpoint Label'), {
      target: { value: 'Before ANOVA' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Checkpoint/i }));
    expect(onSaveCheckpoint).toHaveBeenCalledWith('Before ANOVA');
  });
});
