import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ThemeProvider } from '@mui/material/styles';
import { Button } from '@mui/material';
import notebookDarkTheme from '../notebookDarkTheme';
import ColabNotebookEditor from '../../components/course/ColabNotebookEditor';

describe('notebookDarkTheme button & CTA contrast', () => {
  it('configures dark mode with high-contrast disabled button overrides', () => {
    expect(notebookDarkTheme.palette.mode).toBe('dark');
    expect(notebookDarkTheme.palette.action.disabled).not.toContain('0, 0, 0');
    expect(notebookDarkTheme.components.MuiButton.styleOverrides.contained['&.Mui-disabled'].color).toContain('255, 255, 255');
    expect(notebookDarkTheme.components.MuiButton.styleOverrides.outlined['&.Mui-disabled'].color).toContain('232, 234, 237');
  });

  it('renders disabled contained and outlined buttons with visible light foregrounds', () => {
    render(
      <ThemeProvider theme={notebookDarkTheme}>
        <Button variant="contained" disabled>
          Saving…
        </Button>
        <Button variant="outlined" disabled>
          History
        </Button>
      </ThemeProvider>
    );

    const savingBtn = screen.getByRole('button', { name: 'Saving…' });
    const historyBtn = screen.getByRole('button', { name: 'History' });
    expect(savingBtn).toBeDisabled();
    expect(historyBtn).toBeDisabled();

    const savingColor = window.getComputedStyle(savingBtn).color;
    const historyColor = window.getComputedStyle(historyBtn).color;
    expect(savingColor).not.toBe('rgba(0, 0, 0, 0.26)');
    expect(historyColor).not.toBe('rgba(0, 0, 0, 0.26)');
  });

  it('keeps DataFrame text/html table text dark on white background inside notebookDarkTheme and renders idx_-keyed added cell diffs', () => {
    const notebookJson = {
      nbformat: 4,
      nbformat_minor: 5,
      metadata: {},
      cells: [
        {
          // Deliberately no `id` field (matches backend-added cells)
          cell_type: 'code',
          source: ['import pandas as pd\ndf.head()'],
          execution_count: 1,
          outputs: [
            {
              output_type: 'execute_result',
              execution_count: 1,
              data: {
                'text/html': ['<table><thead><tr><th>Feature 1</th></tr></thead><tbody><tr><td>95.60</td></tr></tbody></table>']
              }
            }
          ]
        }
      ]
    };

    const pendingDiff = {
      showDiffs: true,
      cellChangesById: {
        idx_0: {
          status: 'added',
          cellId: 'idx_0',
          oldSource: '',
          newSource: 'import pandas as pd\ndf.head()',
          addedLines: 2,
          removedLines: 0
        }
      },
      removedCells: [],
      summary: {
        addedCount: 1,
        modifiedCount: 0,
        removedCount: 0,
        totalAddedLines: 2,
        totalRemovedLines: 0,
        hasChanges: true
      }
    };

    const { container } = render(
      <ThemeProvider theme={notebookDarkTheme}>
        <ColabNotebookEditor
          notebookJson={notebookJson}
          colabDark
          pendingDiff={pendingDiff}
        />
      </ThemeProvider>
    );

    // 1. DataFrame HTML output must use dark text (#0f172a -> rgb(15, 23, 42)), not inherited dark-mode #e8eaed
    const td = container.querySelector('td');
    expect(td).toBeInTheDocument();
    expect(window.getComputedStyle(td).color).toBe('rgb(15, 23, 42)');

    // 2. Added cell keyed as idx_0 must render its inline GitHub-style diff
    const inlineDiff = container.querySelector('[data-testid^="cell-git-diff-"]');
    expect(inlineDiff).toBeInTheDocument();
    expect(inlineDiff.textContent).toContain('import pandas as pd');
  });
});
