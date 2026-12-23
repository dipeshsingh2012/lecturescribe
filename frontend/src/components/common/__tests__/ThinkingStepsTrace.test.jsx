import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import ThinkingStepsTrace from '../ThinkingStepsTrace';

const SAMPLE_STEPS = [
  { id: 'workspace', label: 'Workspace & kernel ready', status: 'done', detail: 'CPU kernel', duration_ms: 150 },
  { id: 'notebook', title: 'Notebook context analyzed', status: 'warn', detail: '3 cell(s)', duration_ms: 250 },
  { id: 'llm', label: 'Generating notebook reply', status: 'done', detail: 'Model: Gemini', duration_ms: 2000 }
];

describe('ThinkingStepsTrace', () => {
  it('renders expanded live trace with active step label and stop button while streaming', () => {
    const onCancel = vi.fn();
    render(
      <ThinkingStepsTrace
        steps={[
          { id: 'session', label: 'Loaded session context', status: 'done', duration_ms: 45 },
          { id: 'llm', label: 'Synthesizing first draft', status: 'running', detail: 'Model: Gemini' }
        ]}
        isStreaming
        variant="dark"
        onCancel={onCancel}
      />
    );

    expect(screen.getByText('Thinking · Synthesizing first draft')).toBeInTheDocument();
    expect(screen.getByText('Loaded session context')).toBeInTheDocument();
    expect(screen.getByText('Model: Gemini')).toBeInTheDocument();

    const stopBtn = screen.getByRole('button', { name: 'Stop generating' });
    fireEvent.click(stopBtn);
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it('renders collapsed summary when completed and toggles open on click', () => {
    render(
      <ThinkingStepsTrace
        steps={SAMPLE_STEPS}
        totalDurationMs={2400}
        variant="light"
      />
    );

    const toggleBtn = screen.getByRole('button', { name: 'Expand thinking steps' });
    expect(toggleBtn).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByText('Thought for 2.4s · 3 steps')).toBeInTheDocument();
    expect(screen.queryByText('Workspace & kernel ready')).not.toBeInTheDocument();

    fireEvent.click(toggleBtn);
    expect(screen.getByRole('button', { name: 'Collapse thinking steps' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Workspace & kernel ready')).toBeInTheDocument();
    expect(screen.getByText('Notebook context analyzed')).toBeInTheDocument();
    expect(screen.getByText('2.0s')).toBeInTheDocument();
  });

  it('copies all formatted thinking steps to clipboard without toggling expansion', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true
    });

    render(
      <ThinkingStepsTrace
        steps={SAMPLE_STEPS}
        totalDurationMs={2400}
        variant="dark"
      />
    );

    const copyBtn = screen.getByRole('button', { name: 'Copy thinking steps' });
    fireEvent.click(copyBtn);

    expect(writeText).toHaveBeenCalledTimes(1);
    const copiedText = writeText.mock.calls[0][0];
    expect(copiedText).toContain('Thought for 2.4s · 3 steps');
    expect(copiedText).toContain('✓ Workspace & kernel ready (150ms) — CPU kernel');
    expect(copiedText).toContain('⚠ Notebook context analyzed (250ms) — 3 cell(s)');
    expect(copiedText).toContain('✓ Generating notebook reply (2.0s) — Model: Gemini');
    expect(screen.getByRole('button', { name: 'Expand thinking steps' })).toHaveAttribute('aria-expanded', 'false');
  });

  it('returns null when steps array is empty', () => {
    const { container } = render(<ThinkingStepsTrace steps={[]} />);
    expect(container.firstChild).toBeNull();
  });
});
