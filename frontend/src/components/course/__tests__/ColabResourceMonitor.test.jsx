import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import ColabResourceMonitor from '../ColabResourceMonitor';

const GPU_RESOURCES = {
  python_version: '3.14.4',
  accelerator_label: 'RTX 4050 · CUDA',
  cpu: { percent: 22.5, cores_logical: 16, cores_physical: 8 },
  ram: { used_gb: 6.1, total_gb: 16.0, percent: 38.1 },
  disk: { used_gb: 45.0, total_gb: 250.0, percent: 18.0 },
  gpu: {
    available: true,
    cuda_ready: true,
    name: 'NVIDIA GeForce RTX 4050 Laptop GPU',
    short_name: 'RTX 4050',
    vram_used_mb: 512,
    vram_total_mb: 6144,
    vram_percent: 8.3,
    util_percent: 14,
    temperature_c: 48,
    torch_version: '2.16.0+cu128',
    cuda_version: '12.8'
  }
};

describe('ColabResourceMonitor', () => {
  it('displays GPU accelerator pill and opens popover with CPU, RAM, GPU, Disk, and Restart button', () => {
    const onRefresh = vi.fn();
    const onRestart = vi.fn();
    render(
      <ColabResourceMonitor
        kernel={{ state: 'idle', execution_count: 2 }}
        resources={GPU_RESOURCES}
        onRefresh={onRefresh}
        onRestartKernel={onRestart}
      />
    );

    const btn = screen.getByTestId('colab-resource-monitor-btn');
    expect(btn).toHaveTextContent('Python 3 • RTX 4050 · CUDA');
    expect(btn).toHaveTextContent('RAM');
    expect(btn).toHaveTextContent('GPU');
    expect(btn).toHaveTextContent('Disk');

    fireEvent.click(btn);
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Runtime Resources')).toBeInTheDocument();
    expect(screen.getByText('6.1 / 16 GB')).toBeInTheDocument();
    expect(screen.getByText('0.50 / 6.0 GB')).toBeInTheDocument();
    expect(screen.getByText('22.5%')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Restart runtime/i }));
    expect(onRestart).toHaveBeenCalledTimes(1);
  });

  it('shows CPU-only view without GPU meter when no GPU is available', () => {
    render(
      <ColabResourceMonitor
        resources={{
          ...GPU_RESOURCES,
          accelerator_label: 'CPU',
          gpu: { available: false, cuda_ready: false }
        }}
      />
    );

    const btn = screen.getByTestId('colab-resource-monitor-btn');
    expect(btn).toHaveTextContent('Python 3 • CPU');
    expect(btn).not.toHaveTextContent('GPU');
  });
});
