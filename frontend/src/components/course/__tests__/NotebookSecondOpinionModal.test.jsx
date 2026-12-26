import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import NotebookSecondOpinionModal from '../NotebookSecondOpinionModal';
import {
  buildSecondOpinionFixPrompt,
  formatSecondOpinionReportMarkdown,
} from '../../../hooks/useNotebookSecondOpinion';

const SAMPLE_REPORT = {
  verdict: 'minor_fixes',
  overall_score: 84,
  summary: 'Tasks 1 and 2 are accurate; Task 3 ANOVA needs to be added.',
  reviewer_model: 'Groq GPT-OSS 120B',
  author_model: 'Gemini 3 Flash Preview',
  independent_family: true,
  fresh_run: {
    performed: true,
    total_code_cells: 5,
    passed_cells: 5,
    failed_cells: 0,
    failures: [],
  },
  rubric_checklist: [
    { requirement: 'Task 1: Shapiro-Wilk normality', status: 'met', cell_id: 'cell_fc6e781a', note: 'Verified across 3 sheets' },
    { requirement: 'Task 3: One-way ANOVA', status: 'missing', cell_id: null, note: 'Not yet implemented' },
  ],
  issues: [
    {
      id: 'iss_1',
      severity: 'critical',
      category: 'missing_task',
      title: 'Task 3 One-Way ANOVA missing',
      cell_id: 'cell_98c93b19',
      evidence: 'No ANOVA cell found.',
      suggested_fix: 'Add f_oneway across Features 1-6.',
    },
  ],
  strengths: ['All 3 Excel tabs merged cleanly.'],
};

describe('NotebookSecondOpinionModal', () => {
  it('renders report verdict, independent reviewer badge, checklist, and triggers jump & fix callbacks', () => {
    const onJumpToCell = vi.fn();
    const onFixIssues = vi.fn();
    render(
      <NotebookSecondOpinionModal
        open
        loading={false}
        steps={[]}
        report={SAMPLE_REPORT}
        error={null}
        authorModel="gemini-3-flash-preview"
        onClose={vi.fn()}
        onRunAudit={vi.fn()}
        onStopAudit={vi.fn()}
        onJumpToCell={onJumpToCell}
        onFixIssues={onFixIssues}
      />
    );

    expect(screen.getByTestId('second-opinion-score')).toHaveTextContent('84/100');
    expect(screen.getByTestId('second-opinion-reviewer-badge')).toHaveTextContent('Groq GPT-OSS 120B (Independent)');
    expect(screen.getByText(/Fresh Run: 5\/5 passed/i)).toBeInTheDocument();
    expect(screen.getByText(/Task 3 One-Way ANOVA missing/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Jump to cell_98c93b19/i }));
    expect(onJumpToCell).toHaveBeenCalledWith('cell_98c93b19');

    fireEvent.click(screen.getByRole('button', { name: /Send 1 Issue\(s\) to Co-Pilot to Fix/i }));
    expect(onFixIssues).toHaveBeenCalledWith(SAMPLE_REPORT.issues);
  });

  it('passes freshKernelRerun and focusNotes to onRunAudit', () => {
    const onRunAudit = vi.fn();
    render(
      <NotebookSecondOpinionModal
        open
        loading={false}
        steps={[]}
        report={null}
        error={null}
        onClose={vi.fn()}
        onRunAudit={onRunAudit}
        onStopAudit={vi.fn()}
      />
    );

    fireEvent.click(screen.getByLabelText('Fresh Kernel Re-Run'));
    fireEvent.change(screen.getByLabelText('Optional Focus Notes'), {
      target: { value: 'Check alpha=0.0001' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Run Audit/i }));

    expect(onRunAudit).toHaveBeenCalledWith({
      freshKernelRerun: true,
      reviewerModel: null,
      focusNotes: 'Check alpha=0.0001',
    });
  });

  it('buildSecondOpinionFixPrompt formats actionable cell-referenced instructions', () => {
    const prompt = buildSecondOpinionFixPrompt(SAMPLE_REPORT, SAMPLE_REPORT.issues);
    expect(prompt).toContain('Groq GPT-OSS 120B');
    expect(prompt).toContain('[CRITICAL] Task 3 One-Way ANOVA missing [Cell cell_98c93b19]');
    expect(prompt).toContain('Add f_oneway across Features 1-6.');
  });

  it('copies full formatted markdown audit to clipboard when Copy Audit is clicked', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });

    render(
      <NotebookSecondOpinionModal
        open
        loading={false}
        steps={[]}
        report={SAMPLE_REPORT}
        error={null}
        onClose={vi.fn()}
        onRunAudit={vi.fn()}
        onStopAudit={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Copy audit report/i }));
    expect(writeText).toHaveBeenCalledTimes(1);
    const copiedText = writeText.mock.calls[0][0];
    expect(copiedText).toContain('# Second Opinion Audit — Needs Minor Fixes (84/100)');
    expect(copiedText).toContain('Task 1: Shapiro-Wilk normality');
    expect(copiedText).toContain('Task 3 One-Way ANOVA missing');
    expect(formatSecondOpinionReportMarkdown(SAMPLE_REPORT)).toBe(copiedText);
  });

  it('displays score delta vs prior version and includes version tag in copied markdown', () => {
    const v1 = { ...SAMPLE_REPORT, version: 1, audit_id: 'audit_1', overall_score: 84 };
    const v2 = { ...SAMPLE_REPORT, version: 2, audit_id: 'audit_2', overall_score: 94, verdict: 'ready', issues: [] };

    render(
      <NotebookSecondOpinionModal
        open
        loading={false}
        steps={[]}
        history={[v1, v2]}
        selectedVersion={2}
        onSelectVersion={vi.fn()}
        report={v2}
        error={null}
        onClose={vi.fn()}
        onRunAudit={vi.fn()}
        onStopAudit={vi.fn()}
      />
    );

    expect(screen.getByTestId('second-opinion-score-delta')).toHaveTextContent('+10 vs v1');
    expect(formatSecondOpinionReportMarkdown(v2)).toContain('# Second Opinion Audit v2 — Ready to Submit (94/100)');
  });

  it('detects stale audits, collapses them by default, marks removed cells, and supports selective issue checkboxes', () => {
    const onRunAudit = vi.fn();
    const onFixIssues = vi.fn();
    const staleReport = {
      ...SAMPLE_REPORT,
      version: 1,
      audit_id: 'audit_stale_1',
      cell_count: 16,
      issues: [
        SAMPLE_REPORT.issues[0],
        {
          id: 'iss_2',
          severity: 'warning',
          category: 'visualization',
          title: 'Missing Feature 2 plot',
          cell_id: 'cell_live_1',
          evidence: 'Only Feature 1 shown.',
          suggested_fix: 'Add Feature 2 subplot.',
        },
      ],
    };
    const liveCells = [
      { id: 'cell_live_1', cell_type: 'code', source: 'print(1)' },
    ];

    render(
      <NotebookSecondOpinionModal
        open
        loading={false}
        steps={[]}
        report={staleReport}
        currentCells={liveCells}
        error={null}
        onClose={vi.fn()}
        onRunAudit={onRunAudit}
        onStopAudit={vi.fn()}
        onFixIssues={onFixIssues}
      />
    );

    // Stale banner shown; outdated report collapsed by default
    expect(screen.getByTestId('second-opinion-stale-banner')).toBeInTheDocument();
    expect(screen.queryByTestId('second-opinion-score')).not.toBeInTheDocument();

    // Expanding outdated audit reveals report + removed-cell chip + checkboxes
    fireEvent.click(screen.getByRole('button', { name: /View Outdated Audit/i }));
    expect(screen.getByTestId('second-opinion-score')).toHaveTextContent('84/100');
    expect(screen.getAllByTestId('cell-removed-chip').length).toBeGreaterThanOrEqual(1);

    // Uncheck first issue and verify only the second checked issue is sent
    fireEvent.click(screen.getByLabelText(/Select issue Task 3 One-Way ANOVA missing/i));
    fireEvent.click(screen.getByRole('button', { name: /Send 1 Issue\(s\) to Co-Pilot to Fix/i }));
    expect(onFixIssues).toHaveBeenCalledWith([staleReport.issues[1]]);

    // Run Fresh Audit CTA works directly from stale banner
    fireEvent.click(screen.getByRole('button', { name: /Run Fresh Audit/i }));
    expect(onRunAudit).toHaveBeenCalledTimes(1);
  });

  it('hides the previous report while a new audit is streaming', () => {
    render(
      <NotebookSecondOpinionModal
        open
        loading={true}
        steps={[{ id: 'audit', label: 'Auditing notebook', status: 'running' }]}
        report={SAMPLE_REPORT}
        error={null}
        onClose={vi.fn()}
        onRunAudit={vi.fn()}
        onStopAudit={vi.fn()}
      />
    );

    expect(screen.queryByTestId('second-opinion-score')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Stop/i })).toBeInTheDocument();
  });
});
