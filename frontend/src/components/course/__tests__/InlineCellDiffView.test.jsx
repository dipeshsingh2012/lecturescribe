import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import InlineCellDiffView from '../InlineCellDiffView';

describe('InlineCellDiffView', () => {
  it('renders added/removed stats and fires Accept, Accept & Run, and Reject callbacks', () => {
    const onAccept = vi.fn();
    const onAcceptAndRun = vi.fn();
    const onReject = vi.fn();

    render(
      <InlineCellDiffView
        oldText={'a = 1\nb = 2'}
        newText={'a = 1\nb = 3\nc = 4'}
        onAccept={onAccept}
        onAcceptAndRun={onAcceptAndRun}
        onReject={onReject}
      />
    );

    expect(screen.getByText('+2')).toBeInTheDocument();
    expect(screen.getByText('-1')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Accept cell diff' }));
    fireEvent.click(screen.getByRole('button', { name: 'Accept and run cell diff' }));
    fireEvent.click(screen.getByRole('button', { name: 'Reject cell diff' }));

    expect(onAccept).toHaveBeenCalledTimes(1);
    expect(onAcceptAndRun).toHaveBeenCalledTimes(1);
    expect(onReject).toHaveBeenCalledTimes(1);
  });
});
