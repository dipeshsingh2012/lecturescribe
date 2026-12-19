import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import NotebookStyleCheckModal from '../NotebookStyleCheckModal';

describe('NotebookStyleCheckModal', () => {
  const sampleResult = {
    status: 'success',
    overall_ai_score: 48,
    risk_band: 'moderate',
    breakdown: { code_score: 52, prose_score: 40, course_alignment_score: 50 },
    course_context_used: true,
    summary: 'Detected tutorial comments and one out-of-syllabus import.',
    findings: [
      {
        cell_index: 1,
        cell_id: 'cell_9ac03195',
        cell_type: 'code',
        category: 'code_style',
        severity: 'medium',
        signal: 'tutorial_comments',
        message: 'Contains tutorial-style narration comments.',
        auto_cleanable: true,
      },
    ],
  };

  it('renders 3-pillar score, jumps to cell_id, and triggers quick clean, naturalize, run & verify, and revert', () => {
    const onJumpToCell = vi.fn();
    const onQuickClean = vi.fn();
    const onNaturalizeCell = vi.fn();
    const onRunAndVerify = vi.fn();
    const onRevert = vi.fn();

    render(
      <NotebookStyleCheckModal
        open
        loading={false}
        fixingKey={null}
        error={null}
        result={sampleResult}
        onClose={vi.fn()}
        onRecheck={vi.fn()}
        onJumpToCell={onJumpToCell}
        onQuickClean={onQuickClean}
        onNaturalizeCell={onNaturalizeCell}
        canRevert
        onRevert={onRevert}
        onRunAndVerify={onRunAndVerify}
      />
    );

    expect(screen.getByTestId('ai-style-score')).toHaveTextContent('48%');
    expect(screen.getByText('Code: 52%')).toBeInTheDocument();
    expect(screen.getByText('Prose: 40%')).toBeInTheDocument();
    expect(screen.getByText('Course Drift: 50%')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '#1 · cell_9ac03195' }));
    expect(onJumpToCell).toHaveBeenCalledWith('cell_9ac03195');

    fireEvent.click(screen.getByRole('button', { name: /Quick Clean Boilerplate/i }));
    expect(onQuickClean).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Naturalize/i }));
    expect(onNaturalizeCell).toHaveBeenCalledWith(sampleResult.findings[0]);

    fireEvent.click(screen.getByRole('button', { name: /Run & Verify All Cells/i }));
    expect(onRunAndVerify).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Revert Last Clean/i }));
    expect(onRevert).toHaveBeenCalledTimes(1);
  });
});
