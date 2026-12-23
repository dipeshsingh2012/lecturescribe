import { renderHook, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useCopilotChatStream, upsertThinkingStep } from '../useCopilotChatStream';

function makeSseStream(chunks) {
  const encoder = new TextEncoder();
  let idx = 0;
  return {
    getReader: () => ({
      read: async () => {
        if (idx >= chunks.length) return { done: true, value: undefined };
        const value = encoder.encode(chunks[idx++]);
        return { done: false, value };
      }
    })
  };
}

describe('useCopilotChatStream', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('upsertThinkingStep replaces synthetic init step and updates matching step ids', () => {
    const seeded = [{ id: 'init', label: 'Connecting...', status: 'running' }];
    const s1 = upsertThinkingStep(seeded, { id: 'ctx', label: 'Loading context', status: 'running' });
    expect(s1).toEqual([{ id: 'ctx', label: 'Loading context', status: 'running' }]);

    const s2 = upsertThinkingStep(s1, { id: 'ctx', label: 'Context ready', status: 'done', duration_ms: 80 });
    expect(s2).toEqual([{ id: 'ctx', label: 'Context ready', status: 'done', duration_ms: 80 }]);
  });

  it('streams SSE step events and resolves final result payload', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      headers: { get: () => 'text/event-stream; charset=utf-8' },
      body: makeSseStream([
        'data: {"type":"step","step":{"id":"ctx","label":"Loading context","status":"running"}}\n\n',
        'data: {"type":"step","step":{"id":"ctx","label":"Context ready","status":"done","duration_ms":120}}\n\n',
        'data: {"type":"result","data":{"reply":"Done!","thinking_steps":[{"id":"ctx","label":"Context ready","status":"done","duration_ms":120}]}}\n\n'
      ])
    }));

    const { result } = renderHook(() => useCopilotChatStream());
    let output;
    await act(async () => {
      output = await result.current.streamTurn({
        streamUrl: '/api/course/cs/assignments/studio/s1/chat/stream',
        fallbackUrl: '/api/course/cs/assignments/studio/s1/chat',
        body: { message: 'Hello' },
        initialStep: { id: 'init', label: 'Connecting...', status: 'running' }
      });
    });

    expect(output.data.reply).toBe('Done!');
    expect(output.steps).toHaveLength(1);
    expect(output.steps[0].label).toBe('Context ready');
    expect(result.current.isStreaming).toBe(false);
  });

  it('falls back to fallbackUrl on 404 and parses JSON response cleanly', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({ ok: false, status: 404, json: async () => ({ detail: 'Not found' }) })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({ reply: 'Fallback JSON reply', thinking_steps: [{ id: 'llm', label: 'Done', status: 'done' }] })
      });
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(() => useCopilotChatStream());
    let output;
    await act(async () => {
      output = await result.current.streamTurn({
        streamUrl: '/api/stream',
        fallbackUrl: '/api/fallback',
        body: { message: 'Hi' }
      });
    });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(output.data.reply).toBe('Fallback JSON reply');
    expect(output.steps).toHaveLength(1);
  });

  it('rejects when an SSE stream closes without a result frame', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      headers: { get: () => 'text/event-stream' },
      body: makeSseStream([
        'data: {"type":"step","step":{"id":"ctx","label":"Loading","status":"done"}}\n\n'
      ])
    }));

    const { result } = renderHook(() => useCopilotChatStream());
    await expect(
      act(async () => {
        await result.current.streamTurn({
          streamUrl: '/api/stream',
          body: { message: 'Hi' },
          errorPrefix: 'Co-pilot reply failed'
        });
      })
    ).rejects.toThrow(/stream ended before a response was received/i);
  });
});
