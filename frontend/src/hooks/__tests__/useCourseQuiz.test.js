import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import useCourseQuiz, { filterAcademicQuestions, sanitizeCourseQuizData } from '../useCourseQuiz';

describe('useCourseQuiz hook', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('initializes with default empty state', () => {
    const { result } = renderHook(() => useCourseQuiz(null));
    expect(result.current.quizData).toBeNull();
    expect(result.current.quizLoading).toBe(false);
    expect(result.current.quizError).toBeNull();
    expect(result.current.selectedAnswers).toEqual({});
    expect(result.current.score).toBe(0);
    expect(result.current.isCompleted).toBe(false);
  });

  it('hydrates persisted quiz and user answers from API response', async () => {
    const mockQuizWithAttempts = {
      course_name: 'Applied Mathematics',
      course_slug: 'applied-mathematics',
      lecture_count: 1,
      questions: [
        {
          id: 1,
          question: 'What is a vector space?',
          options: ['A set closed under addition and scaling', 'A number', 'A single point', 'None'],
          correct_index: 0,
          lecture_id: 'vid1',
          lecture_title: 'Session 1',
          timestamp: '00:00'
        }
      ],
      user_answers: { 1: 0 },
      user_score: 1,
      is_completed: true
    };

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => mockQuizWithAttempts
    });

    const { result } = renderHook(() => useCourseQuiz('Applied Mathematics', 'student@example.com'));

    await act(async () => {
      await result.current.fetchOrGenerateQuiz(false);
    });

    expect(result.current.quizData).toEqual(mockQuizWithAttempts);
    expect(result.current.selectedAnswers).toEqual({ 1: 0 });
    expect(result.current.score).toBe(1);
    expect(result.current.isCompleted).toBe(true);
  });

  it('syncs answers and score to backend database API on selectAnswer and deletes on resetQuiz', async () => {
    const mockQuiz = {
      course_name: 'Applied Mathematics',
      course_slug: 'applied-mathematics',
      quiz_id: 'quiz-app-math-1',
      lecture_count: 2,
      questions: [
        {
          id: 1,
          question: 'What is vector rank?',
          options: ['Option A', 'Option B', 'Option C', 'Option D'],
          correct_index: 0,
          explanation: 'Discussed in Session 1.',
          lecture_id: 'vid_1',
          lecture_title: 'Session 1: Vectors',
          timestamp: '15:00'
        },
        {
          id: 2,
          question: 'What is matrix trace?',
          options: ['Sum of diags', 'Det', 'Rank', 'Dimension'],
          correct_index: 0,
          explanation: 'Discussed in Session 2.',
          lecture_id: 'vid_2',
          lecture_title: 'Session 2: Matrices',
          timestamp: '25:00'
        }
      ]
    };

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => mockQuiz
    });

    const { result } = renderHook(() => useCourseQuiz('Applied Mathematics', 'student@example.com'));

    await act(async () => {
      await result.current.fetchOrGenerateQuiz(false);
    });

    expect(result.current.quizData).toEqual(mockQuiz);

    // Answer Q1 correctly
    act(() => {
      result.current.selectAnswer(1, 0);
    });

    expect(result.current.selectedAnswers).toEqual({ 1: 0 });
    expect(result.current.score).toBe(1);
    expect(result.current.isCompleted).toBe(false);

    // Verify DB sync call was made for Q1
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/course/applied-mathematics/quiz/answers'),
      expect.objectContaining({
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_email: 'student@example.com',
          answers: { 1: 0 },
          score: 1,
          completed: false,
          quiz_id: 'quiz-app-math-1'
        })
      })
    );

    // Answer Q2 incorrectly
    act(() => {
      result.current.selectAnswer(2, 1);
    });

    expect(result.current.selectedAnswers).toEqual({ 1: 0, 2: 1 });
    expect(result.current.score).toBe(1);
    expect(result.current.isCompleted).toBe(true);
    expect(result.current.lectureBreakdown['Session 1: Vectors'].correct).toBe(1);
    expect(result.current.lectureBreakdown['Session 2: Matrices'].correct).toBe(0);

    // Reset quiz
    await act(async () => {
      await result.current.resetQuiz();
    });

    expect(result.current.selectedAnswers).toEqual({});
    expect(result.current.score).toBe(0);
    expect(result.current.isCompleted).toBe(false);

    // Verify DB delete call was made
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/course/applied-mathematics/quiz/answers?email=student%40example.com'),
      expect.objectContaining({
        method: 'DELETE'
      })
    );
  });

  it('handles API error gracefully in fetchOrGenerateQuiz', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => ({ detail: 'Course quiz generation failed' })
    });

    const { result } = renderHook(() => useCourseQuiz('Physics 101'));

    await act(async () => {
      await result.current.fetchOrGenerateQuiz(true);
    });

    expect(result.current.quizLoading).toBe(false);
    expect(result.current.quizError).toBe('Course quiz generation failed');
    expect(result.current.quizData).toBeNull();
  });

  it('fetches detailed AI explanation and caches in detailedExplanations', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        detailed_explanation: '### Comprehensive Breakdown\nThe derivative follows from definition.'
      })
    });

    const { result } = renderHook(() => useCourseQuiz('Calculus 1', 'student@example.com'));

    await act(async () => {
      await result.current.fetchDetailedExplanation(1, {
        question: 'What is limit?',
        options: ['A', 'B', 'C', 'D'],
        correct_index: 0,
        explanation: 'Intro',
        timestamp: '10:00',
        lecture_id: 'calc_1'
      });
    });

    expect(result.current.detailedExplanations[1]).toBe('### Comprehensive Breakdown\nThe derivative follows from definition.');
    expect(result.current.explanationLoading['1']).toBe(false);
  });

  it('loads past quiz in review mode and replay mode', async () => {
    const mockPastRun = {
      quiz_id: 'cquiz_999',
      course_name: 'Calculus 1',
      score: 5,
      total_questions: 5,
      answers: { 1: 0, 2: 1 },
      completed: true,
      quiz_json: {
        quiz_id: 'cquiz_999',
        questions: [{ id: 1, question: 'Q1' }, { id: 2, question: 'Q2' }]
      }
    };

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => mockPastRun
    });

    const { result } = renderHook(() => useCourseQuiz('Calculus 1'));

    // Load in review mode
    await act(async () => {
      await result.current.loadPastQuiz('cquiz_999', false);
    });

    expect(result.current.quizData.quiz_id).toBe('cquiz_999');
    expect(result.current.selectedAnswers).toEqual({ 1: 0, 2: 1 });
    expect(result.current.reviewMode).toBe(true);
    expect(result.current.replayingQuizId).toBe(null);

    // Load in replay mode
    await act(async () => {
      await result.current.loadPastQuiz('cquiz_999', true);
    });

    expect(result.current.quizData.quiz_id).toBe('cquiz_999');
    expect(result.current.selectedAnswers).toEqual({});
    expect(result.current.reviewMode).toBe(false);
    expect(result.current.replayingQuizId).toBe('cquiz_999');
    expect(result.current.isReplaying).toBe(true);

    // Exit replay mode returns to active quiz
    await act(async () => {
      await result.current.exitReplay();
    });
    expect(result.current.replayingQuizId).toBe(null);
    expect(result.current.isReplaying).toBe(false);
  });

  it('finishQuiz triggers completion persistence and history refresh', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ status: 'success' })
    });

    const { result } = renderHook(() => useCourseQuiz('Calculus 1', 'student@example.com'));

    act(() => {
      result.current.finishQuiz();
    });

    expect(global.fetch).not.toHaveBeenCalled(); // No quizData yet

    // With quiz data
    const mockQuiz = {
      quiz_id: 'cquiz_100',
      questions: [{ id: 1, correct_index: 0 }]
    };
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => mockQuiz
    });

    await act(async () => {
      await result.current.fetchOrGenerateQuiz(false);
    });

    await act(async () => {
      result.current.finishQuiz();
    });

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/course/calculus-1/quiz/answers'),
      expect.objectContaining({
        method: 'POST',
        body: expect.stringContaining('"completed":true')
      })
    );
  });

  it('calculates 0.5 marks per question and total marks correctly', async () => {
    const mockQuiz = {
      course_name: 'Machine Learning',
      questions: [
        { id: 1, correct_index: 0 },
        { id: 2, correct_index: 1 },
        { id: 3, correct_index: 2 },
        { id: 4, correct_index: 3 }
      ]
    };

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => mockQuiz
    });

    const { result } = renderHook(() => useCourseQuiz('Machine Learning'));

    await act(async () => {
      await result.current.fetchOrGenerateQuiz(false);
    });

    // 4 questions => 4 * 0.5 = 2.0 total marks
    expect(result.current.marksPerQuestion).toBe(0.5);
    expect(result.current.totalMarks).toBe(2.0);
    expect(result.current.earnedMarks).toBe(0.0);

    // Answer Q1 correctly
    act(() => {
      result.current.selectAnswer(1, 0);
    });

    expect(result.current.score).toBe(1);
    expect(result.current.earnedMarks).toBe(0.5);

    // Answer Q2 correctly
    act(() => {
      result.current.selectAnswer(2, 1);
    });

    expect(result.current.score).toBe(2);
    expect(result.current.earnedMarks).toBe(1.0);
  });

  it('runs 30-minute countdown timer and auto-submits quiz when timer reaches zero', async () => {
    vi.useFakeTimers();

    const mockQuiz = {
      quiz_id: 'cquiz_timed',
      course_name: 'Machine Learning',
      questions: [
        { id: 1, correct_index: 0 },
        { id: 2, correct_index: 1 }
      ]
    };

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => mockQuiz
    });

    const { result } = renderHook(() => useCourseQuiz('Machine Learning'));

    await act(async () => {
      await result.current.fetchOrGenerateQuiz(false);
    });

    expect(result.current.timeLeft).toBe(1800);
    expect(result.current.autoSubmitted).toBe(false);
    expect(result.current.examStarted).toBe(false);

    // Timer does NOT auto-start before startExam() is called
    await act(async () => {
      vi.advanceTimersByTime(5000);
    });
    expect(result.current.timeLeft).toBe(1800);

    // Start the exam
    act(() => {
      result.current.startExam();
    });
    expect(result.current.examStarted).toBe(true);

    // Advance 5 seconds after starting exam
    await act(async () => {
      vi.advanceTimersByTime(5000);
    });
    expect(result.current.timeLeft).toBe(1795);

    // Fast-forward to 1 second remaining
    await act(async () => {
      vi.advanceTimersByTime(1794 * 1000);
    });
    expect(result.current.timeLeft).toBe(1);
    expect(result.current.isCompleted).toBe(false);

    // Final second: triggers timer expiry and auto-submission
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });

    expect(result.current.timeLeft).toBe(0);
    expect(result.current.autoSubmitted).toBe(true);
    expect(result.current.isCompleted).toBe(true);

    vi.useRealTimers();
  });

  it('deletes quiz history attempt via deleteQuizHistory', async () => {
    const mockHistory = [
      { quiz_id: 'quiz-1', score: 5, total_questions: 10 },
      { quiz_id: 'quiz-2', score: 8, total_questions: 10 }
    ];

    global.fetch = vi.fn().mockImplementation((url, options) => {
      if (options?.method === 'DELETE') {
        return Promise.resolve({ ok: true, json: async () => ({ status: 'success' }) });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ history: mockHistory })
      });
    });

    const { result } = renderHook(() => useCourseQuiz('Machine Learning', 'student@example.com'));

    await act(async () => {
      await result.current.fetchQuizHistory();
    });

    expect(result.current.quizHistory).toHaveLength(2);

    let success = false;
    await act(async () => {
      success = await result.current.deleteQuizHistory('quiz-1');
    });

    expect(success).toBe(true);
    expect(result.current.quizHistory).toHaveLength(1);
    expect(result.current.quizHistory[0].quiz_id).toBe('quiz-2');
  });

  it('does not populate quizData when generate=false and no quiz exists yet', async () => {
    global.fetch = vi.fn().mockImplementation((url) => {
      if (url.includes('/quiz/history')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ history: [{ quiz_id: 'h1', score: 3, total_questions: 5 }] })
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          course_name: 'Data Science',
          course_slug: 'data-science',
          questions: [],
          exists: false
        })
      });
    });

    const { result } = renderHook(() => useCourseQuiz('Data Science'));

    await act(async () => {
      await result.current.fetchOrGenerateQuiz(false, null, false);
    });

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('generate=false'),
      expect.objectContaining({
        body: JSON.stringify({ regenerate: false, generate: false })
      })
    );
    expect(result.current.quizData).toBeNull();
    expect(result.current.quizLoading).toBe(false);
    expect(result.current.hasFetched).toBe(true);
    expect(result.current.quizHistory).toHaveLength(1);
    expect(result.current.quizHistory[0].quiz_id).toBe('h1');
  });

  it('filters out non-academic exam format and syllabus coverage questions from quiz payload', () => {
    const rawQuestions = [
      {
        id: 1,
        question: 'In the context of the mid-semester examination for this introductory course, which of the following statements is correct regarding the question format?',
        options: ['MCQs only', 'Oral only', 'Coding only', 'None']
      },
      {
        id: 2,
        question: 'What is the primary difference between Supervised Learning and Unsupervised Learning?',
        options: ['Presence of ground truth labels', 'Learning rate schedule', 'Batch size', 'Hardware GPU']
      },
      {
        id: 3,
        question: 'The mid-semester examination syllabus covers all topics up to the _____, excluding advanced topics like Variational Autoencoders and Generative Adversarial Networks.',
        options: ['CNNs', 'VAEs', 'GANs', 'Diffusion']
      }
    ];

    const filtered = filterAcademicQuestions(rawQuestions);
    expect(filtered).toHaveLength(1);
    expect(filtered[0].question).toContain('Supervised Learning');

    const sanitized = sanitizeCourseQuizData({
      course_name: 'Machine Learning',
      questions: rawQuestions,
      total_questions: 3
    });
    expect(sanitized.questions).toHaveLength(1);
    expect(sanitized.total_questions).toBe(1);
    expect(sanitized.questions[0].id).toBe(1);
    expect(sanitized.questions[0].question).toContain('Supervised Learning');
  });

  it('does not populate quizData and keeps exam unstarted when probing existing quiz (generate=false) if quiz was already completed', async () => {
    global.fetch = vi.fn().mockImplementation((url) => {
      if (url.includes('/quiz/history')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ history: [{ quiz_id: 'prev-1', score: 10, total_questions: 10 }] })
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          course_name: 'Machine Learning',
          questions: [
            { id: 1, question: 'Explain Backpropagation', options: ['A', 'B', 'C', 'D'], correct_index: 0 }
          ],
          user_completed: true,
          is_completed: true,
          user_answers: { 1: 0 }
        })
      });
    });

    const { result } = renderHook(() => useCourseQuiz('Machine Learning', 'student@example.com'));

    await act(async () => {
      await result.current.fetchOrGenerateQuiz(false, null, false);
    });

    expect(result.current.quizData).toBeNull();
    expect(result.current.selectedAnswers).toEqual({});
    expect(result.current.examStarted).toBe(false);
    expect(result.current.quizGenerating).toBe(false);
    expect(result.current.quizHistory).toHaveLength(1);
  });

  it('manages quizSettings and submits complexity settings in fetchOrGenerateQuiz', async () => {
    global.fetch = vi.fn().mockImplementation((url) => {
      if (url.includes('/quiz/history')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ history: [] })
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          course_name: 'Machine Learning',
          questions: [
            { id: 1, question: 'Hard Q', options: ['A', 'B'], correct_index: 0, difficulty: 'hard' }
          ],
          total_questions: 1,
          difficulty: 'hard',
          question_types: 'mcq',
          timed: false
        })
      });
    });

    const { result } = renderHook(() => useCourseQuiz('Machine Learning', 'student@example.com'));

    expect(result.current.quizSettings.difficulty).toBe('medium');
    expect(result.current.quizSettings.numQuestions).toBe(30);

    // Update settings via helper
    act(() => {
      result.current.updateQuizSettings({ difficulty: 'hard', numQuestions: 10, timed: false });
    });

    expect(result.current.quizSettings.difficulty).toBe('hard');
    expect(result.current.quizSettings.numQuestions).toBe(10);
    expect(result.current.quizSettings.timed).toBe(false);

    // Generate with custom settings
    await act(async () => {
      await result.current.fetchOrGenerateQuiz(true, { difficulty: 'hard', numQuestions: 10, questionTypes: 'mcq', timed: false });
    });

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/quiz'),
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          regenerate: true,
          generate: true,
          num_questions: 10,
          difficulty: 'hard',
          question_types: 'mcq',
          timed: false,
          time_limit_minutes: 30
        })
      })
    );

    expect(result.current.quizData.difficulty).toBe('hard');
    expect(result.current.timeLeft).toBeNull(); // Untimed mode
  });

  it('sets hasFetched=true after deep-linked loadPastQuiz and preserves the deep-linked quiz', async () => {
    window.history.replaceState({}, '', '/course/machine-learning?tab=quiz&quiz=lms_attempt_14677_cmid_3838');
    global.fetch = vi.fn((url) => {
      if (String(url).includes('/quiz/history/lms_attempt_14677_cmid_3838')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            quiz_id: 'lms_attempt_14677_cmid_3838',
            answers: { 1: 0 },
            quiz_json: {
              quiz_id: 'lms_attempt_14677_cmid_3838',
              source: 'original_lms',
              questions: [
                { id: 1, question: 'Deep link Q?', options: ['A', 'B'], correct_index: null },
              ],
            },
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ history: [] }),
      });
    });

    const { result } = renderHook(() => useCourseQuiz('Machine Learning', 'student@example.com'));

    await waitFor(() => {
      expect(result.current.quizData?.quiz_id).toBe('lms_attempt_14677_cmid_3838');
    });
    expect(result.current.hasFetched).toBe(true);
    expect(result.current.reviewMode).toBe(true);
    window.history.replaceState({}, '', '/');
  });

  it('opens ?mode=solve deep-link in editable Solve Mode without locking on last answer', async () => {
    window.history.replaceState({}, '', '/course/machine-learning?tab=quiz&quiz=lms_attempt_14677_cmid_3838&mode=solve');
    global.fetch = vi.fn((url) => {
      if (String(url).includes('/quiz/history/lms_attempt_14677_cmid_3838')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            quiz_id: 'lms_attempt_14677_cmid_3838',
            answers: { 1: 0 },
            quiz_json: {
              quiz_id: 'lms_attempt_14677_cmid_3838',
              source: 'original_lms',
              has_answer_key: false,
              questions: [
                { id: 1, question: 'Q1?', options: ['A', 'B'], correct_index: null },
                { id: 2, question: 'Q2?', options: ['C', 'D'], correct_index: null }
              ]
            }
          })
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ history: [] })
      });
    });

    const { result } = renderHook(() => useCourseQuiz('Machine Learning', 'student@example.com'));

    await waitFor(() => {
      expect(result.current.quizData?.quiz_id).toBe('lms_attempt_14677_cmid_3838');
    });

    expect(result.current.solveMode).toBe(true);
    expect(result.current.reviewMode).toBe(false);
    expect(result.current.timeLeft).toBeNull();
    expect(result.current.selectedAnswers).toEqual({ 1: 0 });
    expect(result.current.hasOfficialAnswerKey).toBe(false);

    // Selecting the final remaining question in Solve Mode keeps isCompleted false until Finish Quiz
    act(() => {
      result.current.selectAnswer(2, 1);
    });
    expect(result.current.selectedAnswers).toEqual({ 1: 0, 2: 1 });
    expect(result.current.isCompleted).toBe(false);

    // Clear answer still works in Solve Mode
    act(() => {
      result.current.clearAnswer(2);
    });
    expect(result.current.selectedAnswers).toEqual({ 1: 0 });

    window.history.replaceState({}, '', '/');
  });

  it('auto-selects AI-predicted options on solve and supports clearAllAnswers for manual solving', async () => {
    const encoder = new TextEncoder();
    const sseBody = new ReadableStream({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'data: {"type":"question_solved","question_id":1,"ai_solution":{"predicted_index":1,"confidence":"high","reasoning":"R1","model":"Gemini 4 Neon"}}\n\n'
          )
        );
        controller.enqueue(
          encoder.encode(
            'data: {"type":"done","quiz_id":"q_solve","solved_count":1,"total_questions":1,"ai_solve_meta":{"solved_count":1,"total_questions":1,"model":"Gemini 4 Neon"},"answers":{"1":1}}\n\n'
          )
        );
        controller.close();
      }
    });

    global.fetch = vi.fn((url) => {
      if (String(url).endsWith('/solve')) {
        return Promise.resolve({ ok: true, body: sseBody });
      }
      if (String(url).includes('/quiz/history/q_solve')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            quiz_id: 'q_solve',
            answers: {},
            quiz_json: {
              quiz_id: 'q_solve',
              questions: [{ id: 1, question: 'Q1?', options: ['A', 'B'], correct_index: null }]
            }
          })
        });
      }
      return Promise.resolve({ ok: true, json: async () => ({ history: [] }) });
    });

    const { result } = renderHook(() => useCourseQuiz('Machine Learning', 'student@example.com'));
    await act(async () => {
      await result.current.loadPastQuiz('q_solve', 'solve');
    });
    await act(async () => {
      await result.current.solveAllQuestions('q_solve');
    });

    // AI solve automatically selects predicted option (1) without needing a second click
    expect(result.current.aiSolvedCount).toBe(1);
    expect(result.current.quizData.questions[0].correct_index).toBeNull();
    expect(result.current.selectedAnswers).toEqual({ 1: 1 });
    expect(result.current.aiScore).toBe(1);

    // User can clear answers to switch to fresh manual solving, then re-apply AI answers if desired
    act(() => {
      result.current.clearAllAnswers();
    });
    expect(result.current.selectedAnswers).toEqual({});

    act(() => {
      result.current.applyAllAiAnswers();
    });
    expect(result.current.selectedAnswers).toEqual({ 1: 1 });
  });
});
