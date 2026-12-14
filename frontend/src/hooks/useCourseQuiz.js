import { useState, useCallback, useEffect, useRef } from 'react';
import { API_BASE } from '../utils/constants';
import { normalizeCourseSlug, getCourseTabFromPath, getCourseQuizIdFromPath, getCourseQuizModeFromPath } from '../utils/routing';
import { requestDetailedQuizExplanation } from '../utils/quizHelpers';
import { useQuizSolverStream } from './useQuizSolverStream';

export function filterAcademicQuestions(questions) {
  if (!Array.isArray(questions)) return [];
  const bannedPatterns = [
    /\bmid-?semester\s+(?:exam|examination)\b/i,
    /\bmid-?term\s+(?:exam|examination)\b/i,
    /\bend-?semester\s+(?:exam|examination)\b/i,
    /\bquestion\s+format\b/i,
    /\bexam(?:ination)?\s+format\b/i,
    /\bexam(?:ination)?\s+pattern\b/i,
    /\bexam(?:ination)?\s+syllabus\b/i,
    /\bsyllabus\s+covers?\b/i,
    /\bsyllabus\s+coverage\b/i,
    /\bsyllabus\s+for\s+the\s+(?:mid|exam|final|test)\b/i,
    /\bnegative\s+marking\b/i,
    /\bmarking\s+scheme\b/i,
    /\bsubmission\s+deadline\b/i,
    /\bcourse\s+portal\b/i
  ];
  return questions.filter((q) => {
    if (!q || typeof q !== 'object') return false;
    const qText = String(q.question || '');
    return !bannedPatterns.some((pattern) => pattern.test(qText));
  });
}

export function sanitizeCourseQuizData(quizData) {
  if (!quizData || !Array.isArray(quizData.questions)) return quizData;
  const filtered = filterAcademicQuestions(quizData.questions);
  if (filtered.length === quizData.questions.length) return quizData;
  return {
    ...quizData,
    questions: filtered.map((q, idx) => ({ ...q, id: idx + 1 })),
    total_questions: filtered.length
  };
}

export default function useCourseQuiz(courseName, userEmail = null) {
  const cleanCourse = (courseName || '').trim();
  const courseSlug = normalizeCourseSlug(cleanCourse);

  const [quizData, setQuizData] = useState(null);
  const [quizResponseTimeMs, setQuizResponseTimeMs] = useState(null);
  const [quizLoading, setQuizLoading] = useState(false);
  const [quizGenerating, setQuizGenerating] = useState(false);
  const [quizError, setQuizError] = useState(null);
  const [selectedAnswers, setSelectedAnswers] = useState({});

  // Deep Explainer states
  const [detailedExplanations, setDetailedExplanations] = useState({});
  const [explanationResponseTimes, setExplanationResponseTimes] = useState({});
  const [explanationMeta, setExplanationMeta] = useState({});
  const [explanationLoading, setExplanationLoading] = useState({});
  const [expandedExplanation, setExpandedExplanation] = useState({});

  // History & Review/Replay/Solve states
  const [quizHistory, setQuizHistory] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [reviewMode, setReviewMode] = useState(false);
  const [solveMode, setSolveMode] = useState(false);
  const [replayingQuizId, setReplayingQuizId] = useState(null);

  // Quiz Complexity & Settings state
  const [quizSettings, setQuizSettings] = useState({
    difficulty: 'medium', // 'easy' | 'medium' | 'hard' | 'mixed'
    numQuestions: 30,     // 10 | 20 | 30
    questionTypes: 'mixed', // 'mixed' | 'mcq' | 'fill_in_the_blank'
    timed: true,
    timeLimitMinutes: 30,
    generationMode: 'ai_curated', // 'ai_curated' | 'lms_pattern'
    referenceQuizId: 'all'
  });

  const updateQuizSettings = useCallback((newSettings) => {
    setQuizSettings((prev) => ({
      ...prev,
      ...newSettings
    }));
  }, []);

  // Timer & Auto-Submit states
  const [timeLeft, setTimeLeft] = useState(1800); // 30 minutes in seconds
  const [autoSubmitted, setAutoSubmitted] = useState(false);
  const [quizSubmitted, setQuizSubmitted] = useState(false);
  const [examStarted, setExamStarted] = useState(false);
  const [hasFetched, setHasFetched] = useState(false);

  const startExam = useCallback(() => {
    setExamStarted(true);
  }, []);

  const lastSlugRef = useRef(courseSlug);

  const fetchQuizHistory = useCallback(async () => {
    if (!courseSlug) return;
    setHistoryLoading(true);
    try {
      const emailParam = userEmail ? `?email=${encodeURIComponent(userEmail)}` : '';
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/history${emailParam}`);
      if (res.ok) {
        const data = await res.json();
        setQuizHistory(data.history || []);
      }
    } catch (err) {
      console.warn('Failed to fetch quiz history:', err);
    } finally {
      setHistoryLoading(false);
    }
  }, [courseSlug, userEmail]);

  const fetchOrGenerateQuiz = useCallback(async (regenerate = false, settingsOrNumQuestions = null, generate = true) => {
    if (!courseSlug) return;
    setQuizLoading(true);
    setQuizGenerating(Boolean(generate));
    setQuizError(null);
    setReviewMode(false);
    setSolveMode(false);
    setReplayingQuizId(null);
    setQuizSubmitted(false);
    setAutoSubmitted(false);

    // Support both legacy numeric count and rich settings object
    const appliedSettings = typeof settingsOrNumQuestions === 'number'
      ? { ...quizSettings, numQuestions: settingsOrNumQuestions }
      : (settingsOrNumQuestions && typeof settingsOrNumQuestions === 'object'
          ? { ...quizSettings, ...settingsOrNumQuestions }
          : quizSettings);

    const isTimed = appliedSettings.timed !== false;
    const initialSeconds = isTimed ? ((appliedSettings.timeLimitMinutes || appliedSettings.numQuestions || 20) * 60) : null;

    if (regenerate) {
      setTimeLeft(initialSeconds);
    }
    const t0 = performance.now();
    try {
      const payload = !generate
        ? { regenerate, generate }
        : {
            regenerate,
            generate,
            num_questions: appliedSettings.numQuestions,
            difficulty: appliedSettings.difficulty,
            question_types: appliedSettings.questionTypes,
            timed: isTimed,
            time_limit_minutes: appliedSettings.timeLimitMinutes,
            ...(appliedSettings.generationMode === 'lms_pattern'
              ? {
                  generation_mode: 'lms_pattern',
                  reference_quiz_id: appliedSettings.referenceQuizId || 'all'
                }
              : {})
          };
      const emailParam = userEmail ? `?email=${encodeURIComponent(userEmail)}` : '';
      const generateQuery = `generate=${generate}`;
      const url = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz${emailParam ? emailParam + '&' + generateQuery : '?' + generateQuery}`;
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || `Server returned ${res.status}`);
      }

      const data = await res.json();
      const sanitized = sanitizeCourseQuizData(data);
      if (!sanitized || !sanitized.questions || sanitized.questions.length === 0) {
        setQuizData(null);
        setSelectedAnswers({});
        setExamStarted(false);
        fetchQuizHistory();
        return;
      }

      // If user has already completed this quiz and we are NOT actively generating:
      // Don't force them into the recent completed quiz questions on page load. Instead, show the Generate Course Quiz briefing card.
      if (!generate && (data.user_completed || data.is_completed)) {
        setQuizData(null);
        setSelectedAnswers({});
        setExamStarted(false);
        setQuizSubmitted(false);
        fetchQuizHistory();
        return;
      }

      if (sanitized.difficulty) {
        setQuizSettings((prev) => ({
          ...prev,
          difficulty: sanitized.difficulty || prev.difficulty,
          numQuestions: sanitized.total_questions || prev.numQuestions,
          questionTypes: sanitized.question_types || prev.questionTypes,
          timed: sanitized.timed !== undefined ? sanitized.timed : prev.timed,
          timeLimitMinutes: sanitized.duration_minutes || sanitized.time_limit_minutes || prev.timeLimitMinutes
        }));
      }

      const elapsedQuizMs =
        sanitized.response_time_ms ??
        data.response_time_ms ??
        (generate ? Math.max(1, Math.round(performance.now() - t0)) : null);
      setQuizResponseTimeMs(elapsedQuizMs);
      setQuizData(sanitized);

      if (regenerate) {
        setSelectedAnswers({});
        setDetailedExplanations({});
        setExplanationResponseTimes({});
        setExplanationMeta({});
        setQuizSubmitted(false);
        setAutoSubmitted(false);
        setExamStarted(false);
        setTimeLeft(initialSeconds);
        // Reset answers in database if regenerating
        const delEmail = userEmail ? `?email=${encodeURIComponent(userEmail)}` : '';
        fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/answers${delEmail}`, {
          method: 'DELETE'
        }).catch(() => {});
      } else if (data.user_answers && Object.keys(data.user_answers).length > 0) {
        // Restore user's persisted answers directly from database
        setSelectedAnswers(data.user_answers);
        setExamStarted(true);
        if (data.user_completed || data.is_completed) {
          setQuizSubmitted(true);
        }
      } else {
        setSelectedAnswers({});
        setExamStarted(false);
      }
      fetchQuizHistory();
    } catch (err) {
      console.error('Failed to retrieve course quiz from database:', err);
      setQuizError(err.message || 'Unable to load course quiz. Please try again.');
    } finally {
      setQuizLoading(false);
      setQuizGenerating(false);
      setHasFetched(true);
    }
  }, [courseSlug, userEmail, fetchQuizHistory, quizSettings]);

  // Switch quiz state ONLY when truly switching to a different course
  useEffect(() => {
    if (lastSlugRef.current !== courseSlug) {
      lastSlugRef.current = courseSlug;
      setQuizData(null);
      setSelectedAnswers({});
      setDetailedExplanations({});
      setQuizError(null);
      setReviewMode(false);
      setSolveMode(false);
      setReplayingQuizId(null);
      setHasFetched(false);
      if (courseSlug) {
        fetchQuizHistory();
      }
    }
  }, [courseSlug, fetchQuizHistory]);

  const fetchDetailedExplanation = useCallback(async (questionId, questionData) => {
    if (!cleanCourse || !questionData) return;

    const emailParam = userEmail ? `?email=${encodeURIComponent(userEmail)}` : '';
    await requestDetailedQuizExplanation({
      url: `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/explanation${emailParam}`,
      payload: {
        question_id: questionId,
        question: questionData.question,
        options: questionData.options,
        correct_index: questionData.correct_index,
        explanation: questionData.explanation,
        timestamp: questionData.timestamp,
        lecture_id: questionData.lecture_id,
        course_name: cleanCourse,
        regenerate: false
      },
      questionId,
      setExplanationLoading,
      setDetailedExplanations,
      setExplanationResponseTimes,
      setExplanationMeta,
      logLabel: 'Failed to fetch detailed course quiz explanation:'
    });
  }, [courseSlug, cleanCourse, userEmail]);

  const selectAnswer = useCallback((questionId, optionIndex) => {
    // If the quiz is submitted or in review mode, answers are locked
    if (quizSubmitted || autoSubmitted || reviewMode) return;

    setSelectedAnswers((prev) => {
      if (prev[questionId] === optionIndex) return prev;
      const next = { ...prev, [questionId]: optionIndex };

      // Persist directly to Relational Database and history
      if (courseSlug) {
        const total = quizData?.questions?.length || 0;
        const currentScore = (quizData?.questions || []).reduce((acc, q) => {
          const choice = next[q.id];
          return Number.isInteger(q.correct_index) && choice === q.correct_index ? acc + 1 : acc;
        }, 0);
        const isDone = !solveMode && total > 0 && Object.keys(next).length === total;

        fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/answers`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            user_email: userEmail || 'anonymous',
            answers: next,
            score: currentScore,
            completed: isDone,
            quiz_id: quizData?.quiz_id || replayingQuizId
          })
        }).then(() => {
          if (isDone) fetchQuizHistory();
        }).catch((e) => console.warn('Database answer save error:', e));
      }

      return next;
    });
  }, [courseSlug, quizData, replayingQuizId, userEmail, fetchQuizHistory, quizSubmitted, autoSubmitted, reviewMode, solveMode]);

  const clearAnswer = useCallback((questionId) => {
    if (quizSubmitted || autoSubmitted || reviewMode) return;
    setSelectedAnswers((prev) => {
      if (prev[questionId] === undefined) return prev;
      const next = { ...prev };
      delete next[questionId];

      if (courseSlug) {
        const currentScore = (quizData?.questions || []).reduce((acc, q) => {
          const choice = next[q.id];
          return Number.isInteger(q.correct_index) && choice === q.correct_index ? acc + 1 : acc;
        }, 0);

        fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/answers`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            user_email: userEmail || 'anonymous',
            answers: next,
            score: currentScore,
            completed: false,
            quiz_id: quizData?.quiz_id || replayingQuizId
          })
        }).catch((e) => console.warn('Database answer save error:', e));
      }

      return next;
    });
  }, [courseSlug, quizData, replayingQuizId, userEmail, quizSubmitted, autoSubmitted, reviewMode]);

  const finishQuiz = useCallback(() => {
    if (!courseSlug || !quizData) return;
    setQuizSubmitted(true);
    setSolveMode(false);
    const currentScore = (quizData?.questions || []).reduce((acc, q) => {
      const choice = selectedAnswers[q.id];
      return Number.isInteger(q.correct_index) && choice === q.correct_index ? acc + 1 : acc;
    }, 0);

    fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/answers`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        user_email: userEmail || 'anonymous',
        answers: selectedAnswers,
        score: currentScore,
        completed: true,
        quiz_id: quizData?.quiz_id || replayingQuizId
      })
    }).then(() => fetchQuizHistory()).catch(() => {});
  }, [courseSlug, quizData, replayingQuizId, selectedAnswers, userEmail, fetchQuizHistory]);

  const resetQuiz = useCallback(() => {
    setSelectedAnswers({});
    setReviewMode(false);
    setSolveMode(false);
    setQuizSubmitted(false);
    setAutoSubmitted(false);
    setExamStarted(false);
    setQuizData(null);
    const initialSeconds = quizSettings.timed !== false ? ((quizSettings.timeLimitMinutes || quizSettings.numQuestions || 20) * 60) : null;
    setTimeLeft(initialSeconds);
    if (courseSlug) {
      const delEmail = userEmail ? `?email=${encodeURIComponent(userEmail)}` : '';
      fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/answers${delEmail}`, {
        method: 'DELETE'
      }).catch(() => {});
    }
  }, [courseSlug, userEmail, quizSettings]);

  const exitReplay = useCallback(() => {
    setReplayingQuizId(null);
    setReviewMode(false);
    setSolveMode(false);
    setQuizSubmitted(false);
    setAutoSubmitted(false);
    setExamStarted(false);
    const initialSeconds = quizSettings.timed !== false ? ((quizSettings.timeLimitMinutes || quizSettings.numQuestions || 20) * 60) : null;
    setTimeLeft(initialSeconds);
    fetchOrGenerateQuiz(false);
  }, [fetchOrGenerateQuiz, quizSettings]);

  const deleteQuizHistory = useCallback(async (quizId) => {
    if (!courseSlug || !quizId) return false;
    try {
      const emailParam = userEmail ? `?email=${encodeURIComponent(userEmail)}` : '';
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/history/${encodeURIComponent(quizId)}${emailParam}`, {
        method: 'DELETE'
      });
      if (!res.ok) {
        throw new Error('Failed to delete quiz history');
      }
      setQuizHistory((prev) => prev.filter((item) => item.quiz_id !== quizId));
      if (replayingQuizId === quizId) {
        exitReplay();
      }
      return true;
    } catch (err) {
      console.error('Failed to delete quiz attempt:', err);
      return false;
    }
  }, [courseSlug, userEmail, replayingQuizId, exitReplay]);

  const loadPastQuiz = useCallback(async (quizId, modeOrForReplay = false) => {
    if (!courseSlug || !quizId) return;
    const isSolve = modeOrForReplay === 'solve';
    const isReplay = modeOrForReplay === true || modeOrForReplay === 'replay';
    setQuizLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/history/${encodeURIComponent(quizId)}`);
      if (!res.ok) throw new Error('Unable to load past quiz');
      const data = await res.json();
      const quizJson = data.quiz_json || (data.questions ? data : {});
      const sanitized = sanitizeCourseQuizData({
        ...quizJson,
        quiz_id: quizId
      });
      if (sanitized.difficulty) {
        setQuizSettings((prev) => ({
          ...prev,
          difficulty: sanitized.difficulty || prev.difficulty,
          numQuestions: sanitized.total_questions || prev.numQuestions,
          questionTypes: sanitized.question_types || prev.questionTypes,
          timed: sanitized.timed !== undefined ? sanitized.timed : prev.timed,
          timeLimitMinutes: sanitized.duration_minutes || sanitized.time_limit_minutes || prev.timeLimitMinutes
        }));
      }
      setQuizData(sanitized);
      const isPastTimed = sanitized.timed !== false;
      const pastSeconds = isPastTimed ? ((sanitized.duration_minutes || sanitized.time_limit_minutes || 20) * 60) : null;

      if (isSolve) {
        setReplayingQuizId(quizId);
        setSelectedAnswers(data.answers || {});
        setReviewMode(false);
        setSolveMode(true);
        setQuizSubmitted(false);
        setAutoSubmitted(false);
        setExamStarted(true);
        setTimeLeft(null);
      } else if (isReplay) {
        setReplayingQuizId(quizId);
        setSelectedAnswers({});
        setReviewMode(false);
        setSolveMode(false);
        setQuizSubmitted(false);
        setAutoSubmitted(false);
        setExamStarted(false);
        setTimeLeft(pastSeconds);
      } else {
        setReplayingQuizId(null);
        setSelectedAnswers(data.answers || {});
        setReviewMode(true);
        setSolveMode(false);
        setExamStarted(true);
      }
    } catch (err) {
      console.error('Failed to load past quiz run:', err);
      setQuizError(err.message || 'Unable to open past quiz');
    } finally {
      setQuizLoading(false);
      setHasFetched(true);
    }
  }, [courseSlug]);

  const enterSolveMode = useCallback(() => {
    const activeId = quizData?.quiz_id || replayingQuizId || null;
    if (activeId) {
      setReplayingQuizId(activeId);
    }
    setReviewMode(false);
    setSolveMode(true);
    setQuizSubmitted(false);
    setAutoSubmitted(false);
    setExamStarted(true);
    setTimeLeft(null);
  }, [quizData?.quiz_id, replayingQuizId]);

  const applyAiSolution = useCallback((questionId, aiSolution) => {
    if (questionId == null || !aiSolution) return;
    setQuizData((prev) => {
      if (!prev || !Array.isArray(prev.questions)) return prev;
      const nextQuestions = prev.questions.map((q) =>
        Number(q.id) === Number(questionId) ? { ...q, ai_solution: aiSolution } : q
      );
      const solvedCount = nextQuestions.filter((q) => Number.isInteger(q.ai_solution?.predicted_index)).length;
      return {
        ...prev,
        questions: nextQuestions,
        ai_solve_meta: {
          ...(prev.ai_solve_meta || {}),
          model: aiSolution.model || prev.ai_solve_meta?.model,
          solved_count: solvedCount,
          total_questions: nextQuestions.length
        }
      };
    });
    if (Number.isInteger(aiSolution.predicted_index) && aiSolution.predicted_index >= 0) {
      setSelectedAnswers((prev) => ({
        ...prev,
        [questionId]: aiSolution.predicted_index
      }));
    }
  }, []);

  const handleSolveDone = useCallback((doneEvt) => {
    if (doneEvt?.ai_solve_meta) {
      setQuizData((prev) => (prev ? { ...prev, ai_solve_meta: doneEvt.ai_solve_meta } : prev));
    }
    if (doneEvt?.answers && typeof doneEvt.answers === 'object') {
      setSelectedAnswers((prev) => ({ ...prev, ...doneEvt.answers }));
    }
    fetchQuizHistory();
  }, [fetchQuizHistory]);

  const solverStream = useQuizSolverStream({
    courseSlug,
    onQuestionSolved: applyAiSolution,
    onSolveDone: handleSolveDone
  });

  const applyAllAiAnswers = useCallback(() => {
    if (quizSubmitted || autoSubmitted || reviewMode) return;
    const questionsList = quizData?.questions || [];
    if (!questionsList.length) return;
    setSelectedAnswers((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const q of questionsList) {
        const pred = q.ai_solution?.predicted_index;
        if (Number.isInteger(pred) && pred >= 0 && pred < (q.options?.length || 0)) {
          if (next[q.id] !== pred) {
            next[q.id] = pred;
            changed = true;
          }
        }
      }
      if (!changed) return prev;
      if (courseSlug) {
        const currentScore = questionsList.reduce((acc, q) => {
          const choice = next[q.id];
          return Number.isInteger(q.correct_index) && choice === q.correct_index ? acc + 1 : acc;
        }, 0);
        fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/answers`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            user_email: userEmail || 'anonymous',
            answers: next,
            score: currentScore,
            completed: false,
            quiz_id: quizData?.quiz_id || replayingQuizId
          })
        }).catch((e) => console.warn('Database answer save error:', e));
      }
      return next;
    });
  }, [quizSubmitted, autoSubmitted, reviewMode, quizData, courseSlug, userEmail, replayingQuizId]);

  const clearAllAnswers = useCallback(() => {
    if (quizSubmitted || autoSubmitted || reviewMode) return;
    setSelectedAnswers({});
    if (courseSlug && (quizData?.quiz_id || replayingQuizId)) {
      fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/answers`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_email: userEmail || 'anonymous',
          answers: {},
          score: 0,
          completed: false,
          quiz_id: quizData?.quiz_id || replayingQuizId
        })
      }).catch((e) => console.warn('Database answer clear error:', e));
    }
  }, [quizSubmitted, autoSubmitted, reviewMode, courseSlug, quizData?.quiz_id, replayingQuizId, userEmail]);

  // Sync active quiz_id and optional mode=solve into URL query string (?tab=quiz&quiz=<quiz_id>)
  const activeQuizId = replayingQuizId || quizData?.quiz_id || null;
  useEffect(() => {
    if (typeof window === 'undefined' || !courseSlug) return;
    if (getCourseTabFromPath() !== 'quiz') return;
    try {
      const url = new URL(window.location.href);
      const currentParam = url.searchParams.get('quiz');
      const currentMode = url.searchParams.get('mode');
      const targetMode = solveMode ? 'solve' : null;
      if (activeQuizId) {
        if (currentParam !== activeQuizId || currentMode !== targetMode) {
          url.searchParams.set('quiz', activeQuizId);
          if (targetMode) {
            url.searchParams.set('mode', targetMode);
          } else {
            url.searchParams.delete('mode');
          }
          window.history.replaceState({}, '', url.pathname + (url.search || ''));
        }
      } else if ((currentParam || currentMode) && hasFetched) {
        url.searchParams.delete('quiz');
        url.searchParams.delete('mode');
        window.history.replaceState({}, '', url.pathname + (url.search || ''));
      }
    } catch (_) {}
  }, [activeQuizId, solveMode, courseSlug, hasFetched]);

  // Deep-link: auto-load a specific quiz if ?quiz=<quiz_id> is present in the URL
  const deepLinkedQuizRef = useRef('');
  useEffect(() => {
    if (typeof window === 'undefined' || !courseSlug) return;
    if (getCourseTabFromPath() !== 'quiz') return;
    const urlQuizId = getCourseQuizIdFromPath();
    if (!urlQuizId) return;
    const urlQuizMode = getCourseQuizModeFromPath();
    const key = `${courseSlug}:${urlQuizId}:${urlQuizMode || 'review'}`;
    if (deepLinkedQuizRef.current === key) return;
    if (quizData?.quiz_id === urlQuizId || replayingQuizId === urlQuizId) {
      deepLinkedQuizRef.current = key;
      return;
    }
    deepLinkedQuizRef.current = key;
    loadPastQuiz(urlQuizId, urlQuizMode === 'solve' ? 'solve' : false);
  }, [courseSlug, quizData?.quiz_id, replayingQuizId, loadPastQuiz]);

  const totalQuestions = quizData?.questions?.length || 0;
  const answeredCount = Object.keys(selectedAnswers).length;
  const isCompleted = totalQuestions > 0 && ((!solveMode && answeredCount === totalQuestions) || reviewMode || quizSubmitted || autoSubmitted);

  // Countdown Timer & Auto-Submit on Expiry (active in timed mode)
  useEffect(() => {
    if (!examStarted || !quizData || !quizData.questions?.length || isCompleted || reviewMode) {
      return;
    }

    if (timeLeft === null || timeLeft === undefined) {
      return; // Untimed practice mode
    }

    if (timeLeft <= 0) {
      if (!isCompleted && !quizSubmitted) {
        setAutoSubmitted(true);
        finishQuiz();
      }
      return;
    }

    const timer = setInterval(() => {
      setTimeLeft(prev => {
        if (prev <= 1) {
          clearInterval(timer);
          setAutoSubmitted(true);
          finishQuiz();
          return 0;
        }
        return prev - 1;
      });
    }, 1000);

    return () => clearInterval(timer);
  }, [examStarted, quizData, isCompleted, reviewMode, timeLeft, quizSubmitted, finishQuiz]);

  const score = (quizData?.questions || []).reduce((acc, q) => {
    const userChoice = selectedAnswers[q.id];
    return Number.isInteger(q.correct_index) && userChoice === q.correct_index ? acc + 1 : acc;
  }, 0);

  const marksPerQuestion = 0.5;
  const totalMarks = Number((totalQuestions * marksPerQuestion).toFixed(1));
  const earnedMarks = Number((score * marksPerQuestion).toFixed(1));

  // Group performance breakdown by lecture
  const lectureBreakdown = (quizData?.questions || []).reduce((acc, q) => {
    const key = q.lecture_title || q.lecture_id || 'Course Concept';
    if (!acc[key]) {
      acc[key] = { total: 0, correct: 0, lecture_id: q.lecture_id };
    }
    acc[key].total += 1;
    if (Number.isInteger(q.correct_index) && selectedAnswers[q.id] === q.correct_index) {
      acc[key].correct += 1;
    }
    return acc;
  }, {});

  const hasOfficialAnswerKey = (quizData?.questions || []).some((q) => Number.isInteger(q.correct_index));
  const aiSolvedCount = (quizData?.questions || []).filter((q) =>
    Number.isInteger(q.ai_solution?.predicted_index)
  ).length;
  const aiScore = (quizData?.questions || []).reduce((acc, q) => {
    const userChoice = selectedAnswers[q.id];
    const pred = q.ai_solution?.predicted_index;
    return Number.isInteger(pred) && userChoice === pred ? acc + 1 : acc;
  }, 0);

  return {
    quizData,
    quizLoading,
    quizGenerating,
    quizError,
    selectedAnswers,
    isCompleted,
    score,
    totalQuestions,
    answeredCount,
    lectureBreakdown,
    fetchOrGenerateQuiz,
    selectAnswer,
    clearAnswer,
    finishQuiz,
    resetQuiz,
    detailedExplanations,
    explanationResponseTimes,
    quizResponseTimeMs,
    explanationLoading,
    expandedExplanation,
    setExpandedExplanation,
    explanationMeta,
    fetchDetailedExplanation,
    quizHistory,
    historyLoading,
    fetchQuizHistory,
    loadPastQuiz,
    deleteQuizHistory,
    reviewMode,
    solveMode,
    enterSolveMode,
    hasOfficialAnswerKey,
    aiSolvedCount,
    aiScore,
    applyAllAiAnswers,
    clearAllAnswers,
    ...solverStream,
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: Medium] - Scheduled for removal. Reason: Hook return exposure never destructured by callers (used internally only).
    setReviewMode,
    replayingQuizId,
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: High] - Scheduled for removal. Reason: Computed hook return flag never consumed by any component.
    isReplaying: Boolean(replayingQuizId),
    exitReplay,
    timeLeft,
    setTimeLeft,
    autoSubmitted,
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: Medium] - Scheduled for removal. Reason: Hook return exposure never destructured by callers (used internally only).
    quizSubmitted,
    examStarted,
    startExam,
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: Medium] - Scheduled for removal. Reason: Hook return exposure never destructured by callers (used internally only).
    setExamStarted,
    marksPerQuestion,
    totalMarks,
    earnedMarks,
    hasFetched,
    quizSettings,
    setQuizSettings,
    updateQuizSettings
  };
}
