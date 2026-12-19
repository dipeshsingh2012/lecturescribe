import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import WorkspaceFileViewerModal from '../WorkspaceFileViewerModal';

describe('WorkspaceFileViewerModal', () => {
  const originalFetch = global.fetch;
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    URL.createObjectURL = vi.fn(() => 'blob:mock-pdf-url');
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
    vi.restoreAllMocks();
  });

  it('renders embedded PDF preview and switches to Extracted Text view', async () => {
    global.fetch = vi.fn((url) => {
      if (String(url).endsWith('/preview')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({
            status: 'success',
            filename: 'Assignment_10.pdf',
            extension: '.pdf',
            size_bytes: 68887,
            kind: 'pdf',
            page_count: 1,
            has_text_layer: true,
            content: 'Task 1: Compute mean, median, and standard deviation.',
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        blob: () => Promise.resolve(new Blob(['%PDF-1.4'], { type: 'application/pdf' })),
      });
    });

    render(
      <WorkspaceFileViewerModal
        open
        filename="Assignment_10.pdf"
        baseStudioUrl="/api/course/Stats/assignments/studio/sess_1/notebook"
        onClose={vi.fn()}
      />
    );

    const iframe = await screen.findByTitle('PDF preview of Assignment_10.pdf');
    expect(iframe).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Extracted Text' }));
    expect(await screen.findByText(/Task 1: Compute mean, median/)).toBeInTheDocument();
  });

  it('renders CSV dataset table and filters rows by search text', async () => {
    global.fetch = vi.fn(() =>
      Promise.resolve({
        ok: true,
        json: () => Promise.resolve({
          status: 'success',
          filename: 'hypothesis.csv',
          extension: '.csv',
          size_bytes: 2048,
          kind: 'table',
          columns: ['Group', 'Score'],
          rows: [
            ['Alpha', '92'],
            ['Beta', '78'],
          ],
          total_rows: 2,
          truncated: false,
        }),
      })
    );

    render(
      <WorkspaceFileViewerModal
        open
        filename="hypothesis.csv"
        baseStudioUrl="/api/course/Stats/assignments/studio/sess_1/notebook"
        onClose={vi.fn()}
      />
    );

    expect(await screen.findByText('Alpha')).toBeInTheDocument();
    expect(screen.getByText('Beta')).toBeInTheDocument();

    const filterInput = screen.getByLabelText('Filter rows');
    fireEvent.change(filterInput, { target: { value: 'Alpha' } });

    await waitFor(() => {
      expect(screen.getByText('Alpha')).toBeInTheDocument();
      expect(screen.queryByText('Beta')).not.toBeInTheDocument();
    });
  });

  it('renders markdown note content', async () => {
    global.fetch = vi.fn(() =>
      Promise.resolve({
        ok: true,
        json: () => Promise.resolve({
          status: 'success',
          filename: 'study_notes.md',
          extension: '.md',
          size_bytes: 512,
          kind: 'markdown',
          content: '## Hypothesis Notes\nAlways state H0 and H1 clearly.',
          truncated: false,
        }),
      })
    );

    render(
      <WorkspaceFileViewerModal
        open
        filename="study_notes.md"
        baseStudioUrl="/api/course/Stats/assignments/studio/sess_1/notebook"
        onClose={vi.fn()}
      />
    );

    expect(await screen.findByText('Hypothesis Notes')).toBeInTheDocument();
    expect(screen.getByText('Always state H0 and H1 clearly.')).toBeInTheDocument();
  });
});
