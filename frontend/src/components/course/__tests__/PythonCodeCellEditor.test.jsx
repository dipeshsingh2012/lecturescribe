import React, { useState } from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import PythonCodeCellEditor from '../PythonCodeCellEditor';

function ControlledEditor({ initial = '', workspaceFiles = [], allNotebookCode = '', onRunCell }) {
  const [val, setVal] = useState(initial);
  return (
    <PythonCodeCellEditor
      value={val}
      onChange={setVal}
      onRunCell={onRunCell}
      workspaceFiles={workspaceFiles}
      allNotebookCode={allNotebookCode}
    />
  );
}

describe('PythonCodeCellEditor Component', () => {
  it('renders multi-line numbers and syntax-highlighted tokens', () => {
    render(<ControlledEditor initial={'# comment\ndef fit(x):\n    return 42'} />);

    const gutter = screen.getByTestId('python-line-gutter');
    expect(gutter).toHaveTextContent('1');
    expect(gutter).toHaveTextContent('2');
    expect(gutter).toHaveTextContent('3');

    const highlight = screen.getByTestId('python-syntax-highlight');
    expect(highlight).toHaveTextContent('# comment');
    expect(highlight).toHaveTextContent('def fit(x):');
  });

  it('inserts 4 spaces on Tab and triggers onRunCell on Shift+Enter and Ctrl+Enter', () => {
    const onRun = vi.fn();
    render(<ControlledEditor initial="x = 1" onRunCell={onRun} />);

    const textarea = screen.getByDisplayValue('x = 1');
    textarea.focus();
    textarea.setSelectionRange(5, 5);
    fireEvent.keyDown(textarea, { key: 'Tab' });
    expect(textarea.value).toBe('x = 1    ');

    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: true });
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true });
    expect(onRun).toHaveBeenCalledTimes(2);
  });

  it('suggests notebook symbols and pd member completions via Ctrl+Space and accepts or dismisses', async () => {
    render(
      <ControlledEditor
        initial="sca"
        workspaceFiles={[{ filename: 'employees.csv', columns: ['salary', 'department'] }]}
        allNotebookCode={'import pandas as pd\ndef scale_features(df):\n    return df'}
      />
    );

    const textarea = screen.getByDisplayValue('sca');
    textarea.focus();
    textarea.setSelectionRange(3, 3);
    fireEvent.keyDown(textarea, { key: ' ', ctrlKey: true });

    await waitFor(() => {
      const menu = screen.getByTestId('python-autocomplete-menu');
      expect(within(menu).getByText('scale_features')).toBeInTheDocument();
    });

    // Escape closes menu cleanly
    fireEvent.keyDown(textarea, { key: 'Escape' });
    expect(screen.queryByTestId('python-autocomplete-menu')).not.toBeInTheDocument();

    // Re-open on 'pd.' dot trigger -> suggests member 'read_csv'
    fireEvent.change(textarea, { target: { value: 'pd.', selectionStart: 3 } });
    textarea.setSelectionRange(3, 3);
    fireEvent.keyDown(textarea, { key: ' ', ctrlKey: true });

    await waitFor(() => {
      const menu = screen.getByTestId('python-autocomplete-menu');
      expect(within(menu).getByText('read_csv')).toBeInTheDocument();
    });

    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(textarea.value).toBe('pd.read_csv');
  });
});
