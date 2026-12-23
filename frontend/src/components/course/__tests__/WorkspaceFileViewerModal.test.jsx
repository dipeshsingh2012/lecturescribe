import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import WorkspaceFileViewerModal from '../WorkspaceFileViewerModal';

vi.mock('../../../hooks/useWorkspaceFilePreview', () => ({
  useWorkspaceFilePreview: () => ({
    preview: {
      kind: 'table',
      filename: 'dataset.csv',
      size_bytes: 2048,
      columns: ['id', 'value'],
      rows: [['1', '42']],
      total_rows: 1,
      truncated: false
    },
    blobUrl: null,
    loading: false,
    error: null
  }),
  downloadWorkspaceFile: vi.fn()
}));

describe('WorkspaceFileViewerModal minimize/restore', () => {
  it('minimizes into a floating dock pill and restores instantly without closing', () => {
    const onClose = vi.fn();
    render(
      <WorkspaceFileViewerModal
        open
        filename="dataset.csv"
        baseStudioUrl="/api/course/ds/assignments/studio/s1/notebook"
        colabDark
        onClose={onClose}
      />
    );

    expect(screen.getByText('dataset.csv')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Minimize file viewer' }));

    expect(screen.getByTestId('workspace-file-viewer-minimized')).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Restore file viewer' }));
    expect(screen.queryByTestId('workspace-file-viewer-minimized')).not.toBeInTheDocument();
    expect(screen.getByText('dataset.csv')).toBeInTheDocument();
  });
});
