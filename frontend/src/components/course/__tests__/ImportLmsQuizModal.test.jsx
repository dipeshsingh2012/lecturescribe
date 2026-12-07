import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ImportLmsQuizModal from '../quiz/ImportLmsQuizModal';
import PastQuizzesAccordion from '../quiz/PastQuizzesAccordion';
import QuizBriefingCard from '../quiz/QuizBriefingCard';

describe('ImportLmsQuizModal & Original LMS badge', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    global.fetch = vi.fn();
  });

  it('parses preview and saves an Original LMS quiz', async () => {
    const mockParsed = {
      status: 'success',
      saved: false,
      quiz_id: 'lms_attempt_12025_cmid_3296',
      quiz_title: 'Quiz 1',
      source: 'original_lms',
      is_original_lms: true,
      source_label: 'Original LMS',
      question_count: 25,
      score: 25,
      lms_meta: { grade: '25.00 out of 25.00 (100%)' },
      quiz_data: {
        questions: [
          { id: 1, question: 'Which chatbot developed in the 1960s?', options: ['Watson', 'ELIZA'], correct_index: 1 }
        ]
      }
    };

    global.fetch
      .mockResolvedValueOnce({ ok: true, json: async () => mockParsed })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ ...mockParsed, saved: true }) });

    const onImported = vi.fn();
    render(
      <ImportLmsQuizModal
        open={true}
        onClose={vi.fn()}
        courseName="1.7 Introduction to AI in Healthcare"
        userEmail="student@example.com"
        onImported={onImported}
      />
    );

    const textarea = screen.getByPlaceholderText(/Paste full HTML source/i);
    fireEvent.change(textarea, { target: { value: '<html><body><div class="que">...</div></body></html>' } });

    fireEvent.click(screen.getByRole('button', { name: /Parse & Preview/i }));
    await waitFor(() => {
      expect(screen.getByTestId('lms-quiz-preview')).toBeInTheDocument();
    });
    expect(screen.getByText(/25 Questions/i)).toBeInTheDocument();
    expect(screen.getByText(/Correct: ELIZA/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Save Original LMS Quiz/i }));
    await waitFor(() => {
      expect(onImported).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByRole('alert')).toHaveTextContent(/Saved Quiz 1/i);
  });

  it('renders Original LMS badge, LMS Pattern badge, and Generate Similar action in PastQuizzesAccordion', () => {
    const onGenerateSimilar = vi.fn();
    render(
      <PastQuizzesAccordion
        quizHistory={[
          {
            quiz_id: 'lms_attempt_12025_cmid_3296',
            quiz_title: 'Quiz 1',
            source: 'original_lms',
            is_original_lms: true,
            source_label: 'Original LMS',
            score: 25,
            total_questions: 25,
            completed: true,
            created_at: '2026-10-29T18:51:00Z'
          },
          {
            quiz_id: 'cquiz_ai_lmspattern_123',
            quiz_title: 'Practice Quiz (Quiz 1 Pattern)',
            source: 'ai_lms_pattern',
            is_original_lms: false,
            source_label: 'LMS Pattern',
            score: 18,
            total_questions: 20,
            completed: true,
            created_at: '2026-12-07T07:00:00Z'
          }
        ]}
        pastQuizzesOpen={true}
        setPastQuizzesOpen={vi.fn()}
        loadPastQuiz={vi.fn()}
        setReviewingQuestions={vi.fn()}
        setShowSummaryView={vi.fn()}
        setCurrentIdx={vi.fn()}
        onOpenImportModal={vi.fn()}
        onGenerateSimilar={onGenerateSimilar}
      />
    );

    expect(screen.getByText('Quiz 1')).toBeInTheDocument();
    expect(screen.getByText('Original LMS')).toBeInTheDocument();
    expect(screen.getByText('LMS Pattern')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Import LMS Quiz$/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Generate Similar/i }));
    expect(onGenerateSimilar).toHaveBeenCalledWith('lms_attempt_12025_cmid_3296');
  });

  it('shows dual-path Generation Path selector in QuizBriefingCard when Original LMS quizzes exist', () => {
    const onUpdateSettings = vi.fn();
    render(
      <QuizBriefingCard
        courseName="1.7 Introduction to AI in Healthcare"
        isInitialEmptyState={true}
        originalLmsQuizzes={[{ quiz_id: 'lms_attempt_12025_cmid_3296', quiz_title: 'Quiz 1', total_questions: 25 }]}
        quizSettings={{ difficulty: 'medium', numQuestions: 20, questionTypes: 'mixed', timed: true, timeLimitMinutes: 20, generationMode: 'ai_curated', referenceQuizId: 'all' }}
        onUpdateSettings={onUpdateSettings}
        fetchOrGenerateQuiz={vi.fn()}
      />
    );

    expect(screen.getByTestId('quiz-generation-mode-selector')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Match Original LMS Pattern/i }));
    expect(onUpdateSettings).toHaveBeenCalledWith(expect.objectContaining({ generationMode: 'lms_pattern' }));
  });
});
