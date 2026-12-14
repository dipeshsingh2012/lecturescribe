import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useQuizSolverStream } from '../useQuizSolverStream';

function makeSseStream(frames) {
  const encoder = new TextEncoder();
  let index = 0;
  return new ReadableStream({
    pull(controller) {
      if (index < frames.length) {
        controller.enqueue(encoder.encode(frames[index]));
        index += 1;
      } else {
        controller.close();
      }
    }
  });
}

describe('useQuizSolverStream hook', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    localStorage.setItem('lecturescribe_session_token', 'test-token-123');
  });

  it('streams SSE steps, question_solved updates, and done payload', async () => {
    const onQuestionSolved = vi.fn();
    const onSolveDone = vi.fn();

    const frames = [
      'data: {"type":"step","step":{"id":"rag_context","label":"Gathering context","status":"running"}}\n\n',
      'data: {"type":"step","step":{"id":"rag_context","label":"Context ready","status":"done"}}\n\n',
      'data: {"type":"question_solved","question_id":1,"ai_solution":{"predicted_index":2,"confidence":"high","reasoning":"Proof"}}\n\n',
      'data: {"type":"done","quiz_id":"q1","solved_count":1,"total_questions":1,"ai_solve_meta":{"solved_count":1}}\n\n'
    ];

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      body: makeSseStream(frames)
    });

    const { result } = renderHook(() =>
      useQuizSolverStream({
        courseSlug: 'machine-learning',
        onQuestionSolved,
        onSolveDone
      })
    );

    await act(async () => {
      await result.current.solveAllQuestions('q1');
    });

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/course/machine-learning/quiz/history/q1/solve'),
      expect.objectContaining({
        method: 'POST',
        headers: expect.objectContaining({ Authorization: 'Bearer test-token-123' })
      })
    );
    expect(result.current.solverSteps).toEqual([
      { id: 'rag_context', label: 'Context ready', status: 'done' }
    ]);
    expect(onQuestionSolved).toHaveBeenCalledWith(1, expect.objectContaining({ predicted_index: 2 }));
    expect(onSolveDone).toHaveBeenCalledWith(expect.objectContaining({ solved_count: 1 }));
    expect(result.current.solvingQuiz).toBe(false);
    expect(result.current.solverError).toBeNull();
  });

  it('surfaces HTTP 401/403 detail in solverError without leaving loading stuck', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 403,
      json: async () => ({ detail: 'Permission denied: you can only solve your own quizzes.' })
    });

    const { result } = renderHook(() =>
      useQuizSolverStream({
        courseSlug: 'machine-learning',
        onQuestionSolved: vi.fn(),
        onSolveDone: vi.fn()
      })
    );

    await act(async () => {
      await result.current.solveSingleQuestion('q1', 2);
    });

    expect(result.current.solverError).toBe('Permission denied: you can only solve your own quizzes.');
    expect(result.current.solvingQuiz).toBe(false);
    expect(result.current.solvingQuestionId).toBeNull();
  });

  it('cancels an active solve stream cleanly', async () => {
    let capturedSignal = null;
    global.fetch = vi.fn((_, opts) => {
      capturedSignal = opts.signal;
      return new Promise((_, reject) => {
        opts.signal.addEventListener('abort', () => {
          const err = new Error('Aborted');
          err.name = 'AbortError';
          reject(err);
        });
      });
    });

    const { result } = renderHook(() =>
      useQuizSolverStream({
        courseSlug: 'machine-learning',
        onQuestionSolved: vi.fn(),
        onSolveDone: vi.fn()
      })
    );

    let promise;
    act(() => {
      promise = result.current.solveAllQuestions('q1');
    });
    act(() => {
      result.current.cancelSolve();
    });
    await act(async () => {
      await promise;
    });

    expect(capturedSignal.aborted).toBe(true);
    expect(result.current.solvingQuiz).toBe(false);
    expect(result.current.solverError).toBeNull();
  });
});
