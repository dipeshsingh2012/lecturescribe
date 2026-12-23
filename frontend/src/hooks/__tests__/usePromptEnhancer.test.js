import { renderHook, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { usePromptEnhancer } from '../usePromptEnhancer';

describe('usePromptEnhancer', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('enhances a prompt and supports 1-click undo back to original text', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        status: 'success',
        enhanced_prompt: '**Goal:** Plan ResNet training.\n**Constraints:** Do not write code yet.'
      })
    }));

    const { result } = renderHook(() =>
      usePromptEnhancer({ courseSlug: 'ml101', sessionId: 'nb_1', mode: 'notebook' })
    );

    let enhanced;
    await act(async () => {
      enhanced = await result.current.enhancePrompt('plan resnet dont code yet');
    });

    expect(enhanced).toContain('Plan ResNet training');
    expect(result.current.canUndoEnhance).toBe(true);

    let restored;
    act(() => {
      restored = result.current.consumeUndo();
    });
    expect(restored).toBe('plan resnet dont code yet');
    expect(result.current.canUndoEnhance).toBe(false);
  });
});
