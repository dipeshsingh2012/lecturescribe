import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import NotebookReportModal from '../NotebookReportModal';

describe('NotebookReportModal', () => {
  it('renders report preview, unexecuted warning, and download controls', async () => {
    const onClose = vi.fn();
    const onRegenerate = vi.fn();
    const onSaveReport = vi.fn().mockResolvedValue(undefined);
    const onCompileEditedPdf = vi.fn().mockResolvedValue({
      pdf_base64: btoa('%PDF-1.4 edited'),
      pdf_filename: 'DermaMNIST_Report.pdf',
    });

    render(
      <NotebookReportModal
        open={true}
        loading={false}
        error={null}
        reportData={{
          title: 'DermaMNIST Report',
          report_markdown:
            '## Methodology\nWeighted CrossEntropyLoss.\n\n![Representative samples](figure://fig_1)\n\n## Appendix-A: GenAI Tools and Prompts Used\n1. Test prompt',
          figures: { fig_1: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=' },
          figures_embedded: 1,
          executed_cells_count: 0,
          has_execution_outputs: false,
          pdf_base64: btoa('%PDF-1.4 mock'),
          pdf_filename: 'DermaMNIST_Report.pdf',
        }}
        onClose={onClose}
        onRegenerate={onRegenerate}
        onSaveReport={onSaveReport}
        onCompileEditedPdf={onCompileEditedPdf}
      />
    );

    expect(screen.getByText('Academic Assignment Report')).toBeInTheDocument();
    expect(screen.getByText(/No executed cell outputs were found yet/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Weighted CrossEntropyLoss/i).length).toBeGreaterThanOrEqual(2);
    const img = screen.getByRole('img', { name: 'Representative samples' });
    expect(img.getAttribute('src')).toMatch(/^data:image\/png;base64,/);
    expect(screen.getAllByText(/Appendix-A: GenAI Tools and Prompts Used/i).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole('button', { name: /Download PDF/i })).not.toBeDisabled();
    expect(screen.getByRole('button', { name: /Download \.md/i })).not.toBeDisabled();

    // Live edit updates preview immediately, enables Save, and switches button to Compile & Download PDF
    const editor = screen.getByLabelText(/Edit report markdown/i);
    fireEvent.change(editor, { target: { value: '## Custom Discussion\nManually edited paragraph.' } });
    expect(screen.getAllByText(/Manually edited paragraph/i).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole('button', { name: /Compile & Download PDF/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Save$/i }));
    expect(onSaveReport).toHaveBeenCalledWith('## Custom Discussion\nManually edited paragraph.');
    await waitFor(() => expect(screen.getByRole('button', { name: /Regenerate/i })).not.toBeDisabled());

    fireEvent.click(screen.getByRole('button', { name: /Regenerate/i }));
    expect(onRegenerate).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Close report modal/i }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
