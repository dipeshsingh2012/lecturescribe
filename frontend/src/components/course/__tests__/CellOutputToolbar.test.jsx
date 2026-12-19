import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { collapseCarriageReturns, extractCellOutputText } from '../../../utils/notebookOutputUtils';
import { CellOutputActionsMenu } from '../CellOutputToolbar';

describe('notebookOutputUtils & CellOutputActionsMenu', () => {
  it('collapses tqdm carriage-return progress bars into a single final line', () => {
    const noisy = '  0%|   | 0/19.7M\r 50%|#####| 9.8M/19.7M\r100%|##########| 19.7M/19.7M\nDone\n';
    expect(collapseCarriageReturns(noisy)).toBe('100%|##########| 19.7M/19.7M\nDone\n');

    const extracted = extractCellOutputText([
      { output_type: 'stream', name: 'stderr', text: [noisy] },
    ]);
    expect(extracted).toBe('100%|##########| 19.7M/19.7M\nDone');
  });

  it('renders all 4 Colab cell output actions and invokes callbacks', () => {
    const onClearOutput = vi.fn();
    const onOpenFullscreen = vi.fn();

    render(
      <CellOutputActionsMenu
        cellIdx={1}
        outputs={[{ output_type: 'stream', name: 'stdout', text: ['Accuracy: 0.81\n'] }]}
        onClearOutput={onClearOutput}
        onOpenFullscreen={onOpenFullscreen}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Cell 2 output actions/i }));
    expect(screen.getByText('Copy cell output')).toBeInTheDocument();
    expect(screen.getByText('Clear selected output')).toBeInTheDocument();
    expect(screen.getByText('View output fullscreen')).toBeInTheDocument();
    expect(screen.getByText('Copy link to fullscreen output')).toBeInTheDocument();

    fireEvent.click(screen.getByText('View output fullscreen'));
    expect(onOpenFullscreen).toHaveBeenCalledWith(1);

    fireEvent.click(screen.getByRole('button', { name: /Cell 2 output actions/i }));
    fireEvent.click(screen.getByText('Clear selected output'));
    expect(onClearOutput).toHaveBeenCalledWith(1);
  });
});
