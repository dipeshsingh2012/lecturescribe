import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import QuizSettingsSelector from '../quiz/QuizSettingsSelector';
import QuizBriefingCard from '../quiz/QuizBriefingCard';
import QuizQuestionPalette from '../quiz/QuizQuestionPalette';
import QuizResultsSummary from '../quiz/QuizResultsSummary';
import PastQuizzesAccordion from '../quiz/PastQuizzesAccordion';
import GuestLandingPage from '../../home/GuestLandingPage';
import CourseNotesTab from '../CourseNotesTab';

describe('Course Subpages, Landing Page & Quiz Widgets', () => {
  const mockTheme = {
    palette: {
      primary: '#0075ed',
      badgeBg: 'rgba(0,117,237,0.1)',
      cardBg: '#ffffff',
      cardBorder: '#e2e8f0',
      textPrimary: '#0f172a',
      textSecondary: '#475569',
      cardShadow: '0 2px 8px rgba(0,0,0,0.06)'
    }
  };

  it('GuestLandingPage renders value proposition and learning tool cards', () => {
    render(<GuestLandingPage currentTheme={mockTheme} />);
    expect(screen.getByText('Clear lecture notes')).toBeInTheDocument();
    expect(screen.getByText('Find the moment')).toBeInTheDocument();
    expect(screen.getByText('Study with AI')).toBeInTheDocument();
  });

  it('CourseNotesTab renders loading, empty state, and note actions', () => {
    const onCreate = vi.fn();
    const onOpen = vi.fn();
    const onDelete = vi.fn();

    const { rerender } = render(
      <CourseNotesTab
        courseNotes={[]}
        googleUser={{ email: 's@uni.edu' }}
        currentTheme={mockTheme}
        onCreateNewNote={onCreate}
        onOpenNote={onOpen}
        onDeleteNote={onDelete}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: /New Note/i }));
    expect(onCreate).toHaveBeenCalledTimes(1);

    rerender(
      <CourseNotesTab
        courseNotes={[{ note_id: 'n1', title: 'Exam Sheet', content: 'Review PCA and $\\lambda$', updated_at: '2026-12-01T10:00:00Z' }]}
        googleUser={{ email: 's@uni.edu' }}
        currentTheme={mockTheme}
        onCreateNewNote={onCreate}
        onOpenNote={onOpen}
        onDeleteNote={onDelete}
      />
    );
    fireEvent.click(screen.getByText('Exam Sheet'));
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ note_id: 'n1', title: 'Exam Sheet' }));
  });

  it('QuizSettingsSelector applies presets and custom controls', () => {
    const onUpdate = vi.fn();
    render(
      <QuizSettingsSelector
        settings={{ difficulty: 'medium', numQuestions: 20, questionTypes: 'mixed', timed: true, timeLimitMinutes: 20 }}
        onUpdateSettings={onUpdate}
      />
    );

    fireEvent.click(screen.getByText('Quick Warmup'));
    expect(onUpdate).toHaveBeenCalledWith(expect.objectContaining({ difficulty: 'easy', numQuestions: 10 }));
  });

  it('QuizBriefingCard handles start exam and empty-state error display', () => {
    const handleStart = vi.fn();
    const fetchQuiz = vi.fn();
    const { rerender } = render(
      <QuizBriefingCard
        courseName="Algorithms"
        lectureCount={5}
        isInitialEmptyState
        quizError="Timeout error"
        handleStartExam={handleStart}
        fetchOrGenerateQuiz={fetchQuiz}
      />
    );

    expect(screen.getByText('Timeout error')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Generate Course Quiz/i }));
    expect(fetchQuiz).toHaveBeenCalled();

    rerender(
      <QuizBriefingCard
        courseName="Algorithms"
        lectureCount={5}
        totalQuestions={10}
        calcTotalMarks={5}
        handleStartExam={handleStart}
        fetchOrGenerateQuiz={fetchQuiz}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: /Start Exam/i }));
    expect(handleStart).toHaveBeenCalledTimes(1);
  });

  it('QuizQuestionPalette navigates questions and finishes quiz', () => {
    const setIdx = vi.fn();
    const finishQuiz = vi.fn();
    render(
      <QuizQuestionPalette
        sidebarOpen
        setSidebarOpen={vi.fn()}
        timeLeft={600}
        formatTime={(s) => `${Math.floor(s / 60)}:00`}
        answeredCount={1}
        totalQuestions={2}
        calcTotalMarks={1}
        questions={[{ id: 'q1' }, { id: 'q2' }]}
        currentIdx={0}
        setCurrentIdx={setIdx}
        selectedAnswers={{ q1: 0 }}
        finishQuiz={finishQuiz}
        setReviewingQuestions={vi.fn()}
        setShowSummaryView={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: '2' }));
    expect(setIdx).toHaveBeenCalledWith(1);
    fireEvent.click(screen.getByRole('button', { name: /Submit Exam/i }));
    expect(finishQuiz).toHaveBeenCalledTimes(1);
  });

  it('QuizResultsSummary and PastQuizzesAccordion render score stats and load history attempts', () => {
    const setShowSummary = vi.fn();
    const setReviewing = vi.fn();
    const loadPast = vi.fn();

    render(
      <>
        <QuizResultsSummary
          score={3}
          totalQuestions={4}
          calcEarnedMarks={1.5}
          calcTotalMarks={2}
          lectureBreakdown={{ l1: { title: 'Intro', total: 4, correct: 3 } }}
          setShowSummaryView={setShowSummary}
          setReviewingQuestions={setReviewing}
          setCurrentIdx={vi.fn()}
          resetQuiz={vi.fn()}
          setLocalExamStarted={vi.fn()}
          handleBackToOverview={vi.fn()}
        />
        <PastQuizzesAccordion
          quizHistory={[{ id: 'h1', score: 3, total_questions: 4, difficulty: 'medium', created_at: '2026-12-01T10:00:00Z' }]}
          pastQuizzesOpen
          setPastQuizzesOpen={vi.fn()}
          loadPastQuiz={loadPast}
          handleDeleteQuiz={vi.fn()}
          setReviewingQuestions={vi.fn()}
          setShowSummaryView={vi.fn()}
          setCurrentIdx={vi.fn()}
        />
      </>
    );

    expect(screen.getAllByText(/1\.5\s*\/\s*2/).length).toBeGreaterThanOrEqual(1);
    fireEvent.click(screen.getByRole('button', { name: /Review Questions|Review Answers/i }));
    expect(setReviewing).toHaveBeenCalledWith(true);

    fireEvent.click(screen.getByRole('button', { name: /^Review$/i }));
    expect(loadPast).toHaveBeenCalled();
  });
});
