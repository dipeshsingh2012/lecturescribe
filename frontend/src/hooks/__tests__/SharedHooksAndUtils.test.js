import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import useResourceRename from '../useResourceRename';
import useLectureQuiz from '../useLectureQuiz';
import { useCourseNotes } from '../useCourseNotes';
import { useCourseAssignments } from '../useCourseAssignments';
import { requestDetailedQuizExplanation } from '../../utils/quizHelpers';
import {
  isNotebookContent,
  parseDraftToNotebookCells,
  notebookCellsToMarkdown,
  buildIpynbObject,
  downloadDraftAsIpynb
} from '../../utils/notebookUtils';

describe('Shared Hooks and Utilities', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    global.fetch = vi.fn();
  });

  it('useResourceRename manages start, cancel, empty trim guard, and save lifecycle', async () => {
    const handleRename = vi.fn().mockResolvedValueOnce();
    const { result } = renderHook(() => useResourceRename(handleRename));

    act(() => {
      result.current.startRenaming({ id: 'res-1', title: 'Lecture Slides' });
    });
    expect(result.current.editingResourceId).toBe('res-1');
    expect(result.current.renameTitleInput).toBe('Lecture Slides');

    act(() => {
      result.current.setRenameTitleInput('   ');
    });
    await act(async () => {
      await result.current.saveRename('res-1');
    });
    expect(handleRename).not.toHaveBeenCalled();
    expect(result.current.editingResourceId).toBeNull();

    act(() => {
      result.current.startRenaming({ id: 'res-2', filename: 'notes.pdf' });
      result.current.setRenameTitleInput('  Updated Notes  ');
    });
    await act(async () => {
      await result.current.saveRename('res-2');
    });
    expect(handleRename).toHaveBeenCalledWith('res-2', 'Updated Notes');
    expect(result.current.isRenaming).toBe(false);
    expect(result.current.editingResourceId).toBeNull();
  });

  it('requestDetailedQuizExplanation stores explanation and response timing or logs error', async () => {
    const setLoading = vi.fn();
    const setExplanations = vi.fn();
    const setTimes = vi.fn();

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ detailed_explanation: 'Proof complete.', response_time_ms: 350 })
    });

    await requestDetailedQuizExplanation({
      url: '/api/quiz/explanation',
      payload: { question_id: 'q1' },
      questionId: 'q1',
      setExplanationLoading: setLoading,
      setDetailedExplanations: setExplanations,
      setExplanationResponseTimes: setTimes
    });

    expect(setExplanations).toHaveBeenCalledTimes(1);
    expect(setTimes).toHaveBeenCalledTimes(1);
    expect(setLoading).toHaveBeenCalledTimes(2);
  });

  it('useLectureQuiz hydrates, persists selected answers, resets, and fetches explanations', async () => {
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        video_id: 'vid-1',
        questions: [
          { id: 'q1', question: 'Q1?', options: ['A', 'B'], correct_index: 0 },
          { id: 'q2', question: 'Q2?', options: ['C', 'D'], correct_index: 1 }
        ],
        user_answers: { q1: 0 }
      })
    });

    const { result } = renderHook(() => useLectureQuiz({ video_id: 'vid-1', user_email: 'a@b.com' }));
    await act(async () => {
      await result.current.fetchExistingQuiz();
    });

    expect(result.current.totalQuestions).toBe(2);
    expect(result.current.score).toBe(1);
    expect(result.current.isCompleted).toBe(false);

    global.fetch.mockResolvedValueOnce({ ok: true, json: async () => ({}) });
    act(() => {
      result.current.selectAnswer('q2', 1);
    });
    expect(result.current.score).toBe(2);
    expect(result.current.isCompleted).toBe(true);

    global.fetch.mockResolvedValueOnce({ ok: true });
    act(() => {
      result.current.resetQuiz();
    });
    expect(result.current.selectedAnswers).toEqual({});
  });

  it('useCourseNotes fetches, creates, updates, and deletes notes', async () => {
    global.fetch
      .mockResolvedValueOnce({ ok: true, json: async () => ({ notes: [{ note_id: 'n1', title: 'Initial' }] }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ note: { note_id: 'n2', title: 'New Note', content: 'Body' } }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ note: { note_id: 'n2', title: 'Edited', content: 'Updated' } }) })
      .mockResolvedValueOnce({ ok: true });

    const { result } = renderHook(() => useCourseNotes('ML 101', { email: 's@uni.edu' }));
    await waitFor(() => {
      expect(result.current.notes).toHaveLength(1);
    });

    await act(async () => {
      await result.current.createNote('ML 101', 's@uni.edu', 'New Note', 'Body');
    });
    expect(result.current.notes.map((n) => n.note_id)).toContain('n2');

    await act(async () => {
      await result.current.saveNote('ML 101', 'n2', 's@uni.edu', { title: 'Edited', content: 'Updated' });
    });
    expect(result.current.saveStatus).toBe('saved');
    expect(result.current.activeNote.title).toBe('Edited');

    await act(async () => {
      const ok = await result.current.deleteNote('ML 101', 'n2', 's@uni.edu');
      expect(ok).toBe(true);
    });
    expect(result.current.notes.some((n) => n.note_id === 'n2')).toBe(false);
  });

  it('useCourseAssignments fetches assignments and handles upload success & errors', async () => {
    global.fetch
      .mockResolvedValueOnce({ ok: true, json: async () => ({ assignments: [{ assignment_id: 'a1', status: 'completed' }] }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ record: { assignment_id: 'a2', status: 'completed' } }) })
      .mockResolvedValueOnce({ ok: false, status: 400, json: async () => ({ detail: 'Bad PDF' }) });

    const { result } = renderHook(() => useCourseAssignments('ML 101', 'u@uni.edu'));
    await waitFor(() => {
      expect(result.current.assignments).toHaveLength(1);
    });

    const file = new File(['%PDF-1.4'], 'hw1.pdf', { type: 'application/pdf' });
    await act(async () => {
      await result.current.uploadAssignment(file, 'HW 1');
    });
    expect(result.current.assignments[0].assignment_id).toBe('a2');

    await expect(
      act(async () => {
        await result.current.uploadAssignment(file, 'Bad');
      })
    ).rejects.toThrow('Bad PDF');
  });

  it('useCourseAssignments re-fetches with Bearer token when auth token updates after mount', async () => {
    localStorage.removeItem('lecturescribe_session_token');
    global.fetch.mockImplementation(async (_url, opts) => {
      const auth = opts?.headers?.Authorization || '';
      if (auth === 'Bearer fresh-token-xyz') {
        return {
          ok: true,
          json: async () => ({ assignments: [{ assignment_id: 'studio_1', title: 'NLP HW', status: 'completed' }] })
        };
      }
      return { ok: true, json: async () => ({ assignments: [] }) };
    });

    const { result } = renderHook(() => useCourseAssignments('1.3 Introduction to Speech and NLP', 'student@uni.edu'));
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    expect(result.current.assignments).toHaveLength(0);

    // Simulate useGoogleAuth persisting the freshly minted Bearer token after /api/auth/session
    act(() => {
      localStorage.setItem('lecturescribe_session_token', 'fresh-token-xyz');
      window.dispatchEvent(new Event('lecturescribe:auth-token-updated'));
    });

    await waitFor(() => {
      expect(result.current.assignments).toHaveLength(1);
    });
    expect(result.current.assignments[0].assignment_id).toBe('studio_1');
    localStorage.removeItem('lecturescribe_session_token');
  });

  it('notebookUtils detects, round-trips cells, builds nbformat v4, and triggers download', () => {
    const md = '# Title\n\n```python\nx = 10\nprint(x)\n```\n\nSummary text';
    expect(isNotebookContent(md)).toBe(true);
    expect(isNotebookContent('Plain prose', 'make a jupyter notebook')).toBe(true);
    expect(isNotebookContent('Plain prose', 'essay')).toBe(false);

    const cells = parseDraftToNotebookCells(md);
    expect(cells).toHaveLength(3);
    expect(cells[1]).toEqual({ cell_type: 'code', source: 'x = 10\nprint(x)' });

    const roundTrip = notebookCellsToMarkdown(cells);
    expect(roundTrip).toContain('```python\nx = 10\nprint(x)\n```');

    const nb = buildIpynbObject(md);
    expect(nb.nbformat).toBe(4);
    expect(nb.cells[1].source).toEqual(['x = 10\n', 'print(x)']);

    const origCreateUrl = URL.createObjectURL;
    const origRevokeUrl = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:mock');
    URL.revokeObjectURL = vi.fn();
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    try {
      downloadDraftAsIpynb(md, 'Lab 1!');
      expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
      expect(clickSpy).toHaveBeenCalledTimes(1);
      expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock');
    } finally {
      URL.createObjectURL = origCreateUrl;
      URL.revokeObjectURL = origRevokeUrl;
      clickSpy.mockRestore();
    }
  });
});
