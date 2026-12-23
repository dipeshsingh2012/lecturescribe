import { renderHook, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useKernelResources } from '../useKernelResources';

describe('useKernelResources', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('fetches kernel status and runtime resources on mount', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        status: 'success',
        kernel: { state: 'idle', execution_count: 1 },
        resources: {
          python_version: '3.14.4',
          accelerator_label: 'RTX 4050 · CUDA',
          cpu: { percent: 10, cores_logical: 16 },
          ram: { used_gb: 4, total_gb: 16, percent: 25 },
          disk: { used_gb: 50, total_gb: 250, percent: 20 },
          gpu: { available: true, cuda_ready: true, vram_percent: 5 }
        }
      })
    }));

    const { result } = renderHook(() =>
      useKernelResources({ courseSlug: 'ds101', sessionId: 'nb_1', pollIntervalMs: 60000 })
    );

    await waitFor(() => {
      expect(result.current.resources?.accelerator_label).toBe('RTX 4050 · CUDA');
    });
    expect(result.current.kernel?.state).toBe('idle');
  });
});
