import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import CourseQuiz from '../CourseQuiz';
import { LMS_THEMES } from '../../../store/themeStore';

const mockTheme = LMS_THEMES.academic;

const mockQuizData = {
  course_name: 'Machine Learning',
  course_slug: 'machine-learning',
  lecture_count: 2,
  questions: [
    {
      id: 1,
      question: 'What is loss function $L(\\theta)$ in supervised learning?',
      options: [
        'Empirical risk measure',
        'Constant learning rate',
        'Determinant of weight matrix',
        'Initial bias term'
      ],
      correct_index: 0,
      explanation: 'Taught in Supervised Learning Foundations at [12:30].',
      lecture_id: 'vid_ml_1',
      lecture_title: 'Supervised Learning Foundations',
      timestamp: '12:30',
      difficulty: 'medium'
    }
  ]
};

describe('CourseQuiz Component', () => {
  it('renders initial state with Generate Course Quiz button and course name', () => {
    const fetchOrGenerateQuiz = vi.fn();
    render(
      <CourseQuiz
        courseName="Machine Learning"
        lectureCount={3}
        quizData={null}
        quizLoading={false}
        quizError={null}
        selectedAnswers={{}}
        isCompleted={false}
        score={0}
        totalQuestions={0}
        answeredCount={0}
        lectureBreakdown={{}}
        fetchOrGenerateQuiz={fetchOrGenerateQuiz}
        selectAnswer={vi.fn()}
        resetQuiz={vi.fn()}
        handleSelectLecture={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText('Machine Learning Comprehensive Quiz')).toBeInTheDocument();
    const btn = screen.getByRole('button', { name: /Generate Course Quiz/i });
    expect(btn).toBeInTheDocument();
    fireEvent.click(btn);
    expect(fetchOrGenerateQuiz).toHaveBeenCalledWith(true, expect.any(Object));
  });

  it('renders normal loading spinner when quizLoading is true and quizGenerating is false', () => {
    render(
      <CourseQuiz
        courseName="Machine Learning"
        lectureCount={3}
        quizData={null}
        quizLoading={true}
        quizGenerating={false}
        quizError={null}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Loading course quizzes.../i)).toBeInTheDocument();
    expect(screen.queryByText(/Synthesizing Course-Wide Quiz/i)).not.toBeInTheDocument();
  });

  it('renders synthesizing spinner when quizGenerating is true', () => {
    render(
      <CourseQuiz
        courseName="Machine Learning"
        lectureCount={3}
        quizData={null}
        quizLoading={true}
        quizGenerating={true}
        quizError={null}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Synthesizing Course-Wide Quiz.../i)).toBeInTheDocument();
  });

  it('renders question, lecture badge, options, and allows answering with lecture navigation', () => {
    const selectAnswer = vi.fn();
    const handleSelectLecture = vi.fn();

    render(
      <CourseQuiz
        courseName="Machine Learning"
        lectureCount={2}
        quizData={mockQuizData}
        quizLoading={false}
        quizError={null}
        selectedAnswers={{ 1: 0 }}
        isCompleted={true}
        score={1}
        totalQuestions={1}
        answeredCount={1}
        lectureBreakdown={{
          'Supervised Learning Foundations': { total: 1, correct: 1, lecture_id: 'vid_ml_1' }
        }}
        fetchOrGenerateQuiz={vi.fn()}
        selectAnswer={selectAnswer}
        resetQuiz={vi.fn()}
        handleSelectLecture={handleSelectLecture}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getAllByText(/Supervised Learning Foundations/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/12:30/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Correct!/i)).toBeInTheDocument();

    const openLectureBtn = screen.getByRole('button', { name: /Open Supervised Learning Foundations/i });
    expect(openLectureBtn).toBeInTheDocument();
    fireEvent.click(openLectureBtn);
    expect(handleSelectLecture).toHaveBeenCalledWith('vid_ml_1', 'Machine Learning', '12:30');
  });

  it('clicking timestamp badge in header navigates with lecture and timestamp', () => {
    const handleSelectLecture = vi.fn();
    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{}}
        examStarted={true}
        handleSelectLecture={handleSelectLecture}
        currentTheme={mockTheme}
      />
    );

    const tsChip = screen.getByText('12:30');
    fireEvent.click(tsChip);
    expect(handleSelectLecture).toHaveBeenCalledWith('vid_ml_1', 'Machine Learning', '12:30');
  });

  it('clicking Finish Quiz calls finishQuiz and opens Summary View', () => {
    const finishQuiz = vi.fn();
    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{ 1: 0 }}
        score={1}
        totalQuestions={1}
        answeredCount={1}
        finishQuiz={finishQuiz}
        currentTheme={mockTheme}
      />
    );

    const finishBtn = screen.getByRole('button', { name: /Finish Quiz/i });
    expect(finishBtn).toBeInTheDocument();
    fireEvent.click(finishBtn);
    expect(finishQuiz).toHaveBeenCalled();
    expect(screen.getByText(/100%/i)).toBeInTheDocument();
  });

  it('does not display Detailed AI Explanation while exam is active and uncompleted', () => {
    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{ 1: 0 }}
        score={0}
        totalQuestions={2}
        answeredCount={1}
        examStarted={true}
        isCompleted={false}
        reviewMode={false}
        currentTheme={mockTheme}
      />
    );

    expect(screen.queryByText(/Detailed AI Explanation/i)).not.toBeInTheDocument();
  });

  it('renders Detailed AI Explanation accordion when quiz is completed and triggers fetchDetailedExplanation on click', () => {
    const fetchDetailedExplanation = vi.fn();
    const setExpandedExplanation = vi.fn();
    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{ 1: 0 }}
        isCompleted={true}
        score={1}
        totalQuestions={1}
        answeredCount={1}
        fetchDetailedExplanation={fetchDetailedExplanation}
        setExpandedExplanation={setExpandedExplanation}
        currentTheme={mockTheme}
      />
    );

    const accordion = screen.getByText(/Detailed AI Explanation/i);
    expect(accordion).toBeInTheDocument();
    fireEvent.click(accordion);
    expect(fetchDetailedExplanation).toHaveBeenCalledWith(1, mockQuizData.questions[0]);
  });

  it('renders Past Course Quizzes section and allows Review, Replay, and Delete', async () => {
    const loadPastQuiz = vi.fn();
    const deleteQuizHistory = vi.fn().mockResolvedValue(true);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const mockHistory = [
      {
        quiz_id: 'cquiz_123',
        created_at: '2026-10-08T06:00:00Z',
        score: 4,
        total_questions: 5,
        completed: true
      }
    ];

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{}}
        quizHistory={mockHistory}
        loadPastQuiz={loadPastQuiz}
        deleteQuizHistory={deleteQuizHistory}
        currentTheme={mockTheme}
      />
    );

    const accordionSummary = screen.getByText(/Past Course Quizzes/i);
    expect(accordionSummary).toBeInTheDocument();
    fireEvent.click(accordionSummary);

    expect(screen.getByText(/4 \/ 5 \(80%\)/i)).toBeInTheDocument();

    const reviewBtn = screen.getByRole('button', { name: /Review/i });
    fireEvent.click(reviewBtn);
    expect(loadPastQuiz).toHaveBeenCalledWith('cquiz_123', false);

    const replayBtn = screen.getByRole('button', { name: /Replay/i });
    fireEvent.click(replayBtn);
    expect(loadPastQuiz).toHaveBeenCalledWith('cquiz_123', true);

    const deleteBtn = screen.getByLabelText(/Delete quiz attempt/i);
    await act(async () => {
      fireEvent.click(deleteBtn);
    });
    expect(window.confirm).toHaveBeenCalled();
    expect(deleteQuizHistory).toHaveBeenCalledWith('cquiz_123');
  });

  it('automatically triggers fetchQuizHistory on mount and displays past quizzes in initial empty state', () => {
    const fetchQuizHistory = vi.fn();
    const mockHistory = [
      {
        quiz_id: 'cquiz_past_1',
        created_at: '2026-10-10T10:00:00Z',
        score: 5,
        total_questions: 5,
        completed: true
      }
    ];

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={null}
        quizLoading={false}
        quizHistory={mockHistory}
        fetchQuizHistory={fetchQuizHistory}
        currentTheme={mockTheme}
      />
    );

    expect(fetchQuizHistory).toHaveBeenCalled();
    expect(screen.getByText(/Past Course Quizzes/i)).toBeInTheDocument();
    expect(screen.getByText(/5 \/ 5 \(100%\)/i)).toBeInTheDocument();
  });

  it('renders replay mode banner with cross dismiss button and triggers exitReplay', () => {
    const exitReplay = vi.fn();

    const { rerender } = render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{}}
        examStarted={true}
        replayingQuizId="cquiz_123"
        exitReplay={exitReplay}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Replaying past quiz attempt/i)).toBeInTheDocument();
    const returnBtn = screen.getByRole('button', { name: /Return to Current Quiz/i });
    expect(returnBtn).toBeInTheDocument();

    const closeBtn = screen.getByLabelText(/Close replay banner/i);
    expect(closeBtn).toBeInTheDocument();
    fireEvent.click(closeBtn);
    expect(screen.queryByText(/Replaying past quiz attempt/i)).not.toBeInTheDocument();

    // Re-render without dismissed state to test exitReplay
    rerender(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{}}
        examStarted={true}
        replayingQuizId="cquiz_456"
        exitReplay={exitReplay}
        currentTheme={mockTheme}
      />
    );

    const newReturnBtn = screen.getByRole('button', { name: /Return to Current Quiz/i });
    fireEvent.click(newReturnBtn);
    expect(exitReplay).toHaveBeenCalledTimes(1);
  });

  it('allows clicking and selecting options during replay mode', () => {
    const selectAnswer = vi.fn();

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{}}
        examStarted={true}
        replayingQuizId="cquiz_123"
        selectAnswer={selectAnswer}
        currentTheme={mockTheme}
      />
    );

    const firstOption = screen.getByText(mockQuizData.questions[0].options[0]);
    expect(firstOption).toBeInTheDocument();
    fireEvent.click(firstOption);
    expect(selectAnswer).toHaveBeenCalledWith(1, 0);
  });

  it('renders fill in the blank question badge and correct term on answer', () => {
    const mockFitbQuiz = {
      course_name: 'Machine Learning',
      course_slug: 'machine-learning',
      questions: [
        {
          id: 10,
          type: 'fill_in_the_blank',
          question: 'In deep learning, the gradient of the loss is propagated via _____.',
          blank_answer: 'backpropagation',
          options: ['backpropagation', 'feedforward', 'dropout', 'pooling'],
          correct_index: 0,
          explanation: 'Backpropagation computes gradients using the chain rule.',
          lecture_id: 'vid_ml_2',
          difficulty: 'medium'
        }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockFitbQuiz}
        quizLoading={false}
        selectedAnswers={{ 10: 0 }}
        score={1}
        totalQuestions={1}
        answeredCount={1}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/fill in the blank/i)).toBeInTheDocument();
    expect(screen.getAllByText('backpropagation').length).toBeGreaterThan(0);
  });

  it('supports single-question pagination with Previous/Next buttons and 0.5 Mark badges', () => {
    const multiQuestionQuiz = {
      course_name: 'Machine Learning',
      course_slug: 'machine-learning',
      questions: [
        {
          id: 1,
          question: 'Question 1: What is linear regression?',
          options: ['A line', 'A circle', 'A tree', 'A network'],
          correct_index: 0
        },
        {
          id: 2,
          question: 'Question 2: What is logistic regression?',
          options: ['Sigmoid classifier', 'Clustering', 'Sorting', 'Hashing'],
          correct_index: 0
        }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={multiQuestionQuiz}
        quizLoading={false}
        selectedAnswers={{}}
        totalQuestions={2}
        answeredCount={0}
        timeLeft={1800}
        examStarted={true}
        currentTheme={mockTheme}
      />
    );

    // Initial page shows Question 1
    expect(screen.getByText(/Question 1: What is linear regression\?/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Question 1 of 2/i).length).toBeGreaterThan(0);
    expect(screen.getByText('0.5 Mark')).toBeInTheDocument();

    // Previous button is disabled on page 1
    const prevBtn = screen.getByRole('button', { name: /Previous/i });
    expect(prevBtn).toBeDisabled();

    // Next button advances to Question 2
    const nextBtn = screen.getByRole('button', { name: /Next/i });
    expect(nextBtn).toBeEnabled();
    fireEvent.click(nextBtn);

    expect(screen.getByText(/Question 2: What is logistic regression\?/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Question 2 of 2/i).length).toBeGreaterThan(0);
    expect(prevBtn).toBeEnabled();
  });

  it('renders collapsible question palette sidebar showing Marked and Remaining counts, and toggles visibility', () => {
    const multiQuestionQuiz = {
      course_name: 'Machine Learning',
      course_slug: 'machine-learning',
      questions: [
        { id: 1, question: 'Question 1', options: ['A', 'B'], correct_index: 0 },
        { id: 2, question: 'Question 2', options: ['C', 'D'], correct_index: 1 },
        { id: 3, question: 'Question 3', options: ['E', 'F'], correct_index: 0 }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={multiQuestionQuiz}
        quizLoading={false}
        selectedAnswers={{ 1: 0 }} // 1 marked, 2 remaining
        totalQuestions={3}
        answeredCount={1}
        timeLeft={1740} // 29m 00s
        marksPerQuestion={0.5}
        totalMarks={1.5}
        currentTheme={mockTheme}
      />
    );

    // Verify Timer and Palette metrics
    expect(screen.getAllByText(/29:00/).length).toBeGreaterThan(0);
    expect(screen.getAllByText('Marked').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Remaining').length).toBeGreaterThan(0);
    expect(screen.getByText(/Total 1.5 Marks/i)).toBeInTheDocument();
    expect(screen.getByText('Exam Overview')).toBeInTheDocument();

    // Clicking palette button 3 jumps straight to question 3
    const q3PaletteBtn = screen.getByRole('button', { name: '3' });
    fireEvent.click(q3PaletteBtn);
    expect(screen.getAllByText(/Question 3 of 3/i).length).toBeGreaterThan(0);

    // Toggle sidebar visibility
    const hideSidebarBtn = screen.getByRole('button', { name: /Hide Overview/i });
    fireEvent.click(hideSidebarBtn);
    expect(screen.queryByText('Exam Overview')).not.toBeInTheDocument();

    // Show sidebar again
    const showSidebarBtn = screen.getByRole('button', { name: /Overview/i });
    fireEvent.click(showSidebarBtn);
    expect(screen.getByText('Exam Overview')).toBeInTheDocument();
  });

  it('displays auto-submission timeout banner when time expires', () => {
    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{}}
        isCompleted={true}
        score={0}
        totalQuestions={1}
        answeredCount={0}
        autoSubmitted={true}
        earnedMarks={0.0}
        totalMarks={0.5}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Time Expired/i)).toBeInTheDocument();
    expect(screen.getByText(/The 30-minute exam time limit reached zero/i)).toBeInTheDocument();
    expect(screen.getByText(/Score: 0 \/ 0.5 Marks/i)).toBeInTheDocument();
  });

  it('allows clicking Review Questions after autoSubmitted to inspect questions', () => {
    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        quizLoading={false}
        selectedAnswers={{ 1: 0 }}
        isCompleted={true}
        score={1}
        totalQuestions={1}
        answeredCount={1}
        autoSubmitted={true}
        earnedMarks={0.5}
        totalMarks={0.5}
        currentTheme={mockTheme}
      />
    );

    // Initial view shows summary view due to autoSubmitted
    expect(screen.getByText(/Time Expired/i)).toBeInTheDocument();
    const reviewBtn = screen.getByRole('button', { name: /Review Questions/i });
    expect(reviewBtn).toBeInTheDocument();

    // Clicking Review Questions reveals question card and review banner
    fireEvent.click(reviewBtn);
    expect(screen.getByText(/What is loss function/i)).toBeInTheDocument();
    expect(screen.getByText(/Viewing graded exam answers/i)).toBeInTheDocument();
  });

  it('supports keyboard ArrowLeft and ArrowRight navigation between questions', () => {
    const multiQuestionQuiz = {
      course_name: 'Machine Learning',
      course_slug: 'machine-learning',
      questions: [
        { id: 1, question: 'Question 1', options: ['A', 'B'], correct_index: 0 },
        { id: 2, question: 'Question 2', options: ['C', 'D'], correct_index: 1 }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={multiQuestionQuiz}
        quizLoading={false}
        selectedAnswers={{}}
        totalQuestions={2}
        answeredCount={0}
        examStarted={true}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getAllByText(/Question 1 of 2/i).length).toBeGreaterThan(0);

    // ArrowRight advances to Question 2
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(screen.getAllByText(/Question 2 of 2/i).length).toBeGreaterThan(0);

    // ArrowLeft goes back to Question 1
    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(screen.getAllByText(/Question 1 of 2/i).length).toBeGreaterThan(0);
  });

  it('renders Clear Selection button and invokes clearAnswer', () => {
    const clearAnswer = vi.fn();
    const multiQuestionQuiz = {
      course_name: 'Machine Learning',
      course_slug: 'machine-learning',
      questions: [
        { id: 1, question: 'Question 1', options: ['A', 'B'], correct_index: 0 },
        { id: 2, question: 'Question 2', options: ['C', 'D'], correct_index: 1 }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={multiQuestionQuiz}
        quizLoading={false}
        selectedAnswers={{ 1: 0 }}
        totalQuestions={2}
        answeredCount={1}
        clearAnswer={clearAnswer}
        currentTheme={mockTheme}
      />
    );

    const clearBtn = screen.getByRole('button', { name: /Clear Selection/i });
    expect(clearBtn).toBeInTheDocument();
    fireEvent.click(clearBtn);
    expect(clearAnswer).toHaveBeenCalledWith(1);
  });

  it('renders exam briefing screen with Start Exam button, and clicking Start Exam begins the exam', () => {
    const startExam = vi.fn();
    const multiQuestionQuiz = {
      course_name: 'Machine Learning',
      course_slug: 'machine-learning',
      questions: [
        { id: 1, question: 'Question 1: What is ML?', options: ['A', 'B'], correct_index: 0 },
        { id: 2, question: 'Question 2: What is DL?', options: ['C', 'D'], correct_index: 1 }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={multiQuestionQuiz}
        quizLoading={false}
        selectedAnswers={{}}
        totalQuestions={2}
        answeredCount={0}
        examStarted={false}
        startExam={startExam}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Machine Learning Comprehensive Exam/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Minutes/i).length).toBeGreaterThan(0);
    expect(screen.getByText('2 Questions')).toBeInTheDocument();

    const startBtn = screen.getByRole('button', { name: /Start Exam/i });
    expect(startBtn).toBeInTheDocument();

    fireEvent.click(startBtn);
    expect(startExam).toHaveBeenCalled();
    expect(screen.getByText(/Question 1: What is ML\?/i)).toBeInTheDocument();
  });

  it('starts review from Question 1 rather than the last question after submitting multi-question quiz', () => {
    const finishQuiz = vi.fn();
    const multiQuestionQuiz = {
      course_name: 'Machine Learning',
      course_slug: 'machine-learning',
      questions: [
        { id: 1, question: 'Question 1: What is ML?', options: ['A', 'B'], correct_index: 0, explanation: 'Expl 1' },
        { id: 2, question: 'Question 2: What is DL?', options: ['C', 'D'], correct_index: 1, explanation: 'Expl 2' }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={multiQuestionQuiz}
        quizLoading={false}
        selectedAnswers={{ 1: 0, 2: 1 }}
        totalQuestions={2}
        answeredCount={2}
        examStarted={true}
        isCompleted={true}
        score={2}
        finishQuiz={finishQuiz}
        currentTheme={mockTheme}
      />
    );

    // Click Next to reach Question 2
    const nextBtn = screen.getByRole('button', { name: /Next Question/i });
    fireEvent.click(nextBtn);
    expect(screen.getByText(/Question 2: What is DL\?/i)).toBeInTheDocument();

    // On last question, button is "Finish Quiz"
    const finishBtn = screen.getByRole('button', { name: /Finish Quiz/i });
    expect(finishBtn).toBeInTheDocument();
    fireEvent.click(finishBtn);
    expect(finishQuiz).toHaveBeenCalled();

    // Summary scorecard is now displayed
    const reviewBtn = screen.getByRole('button', { name: /Review Questions/i });
    expect(reviewBtn).toBeInTheDocument();

    // Clicking Review Questions should reset currentIdx to 0 (Question 1)
    fireEvent.click(reviewBtn);
    expect(screen.getByText(/Question 1: What is ML\?/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Question 1 of 2/i)[0]).toBeInTheDocument();
  });

  it('renders breadcrumb navigation in Results Summary view and returns to quiz home', () => {
    const resetQuiz = vi.fn();
    const onBackToCourses = vi.fn();
    const onBackToCourseLectures = vi.fn();

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        autoSubmitted={true}
        totalQuestions={1}
        score={1}
        resetQuiz={resetQuiz}
        onBackToCourses={onBackToCourses}
        onBackToCourseLectures={onBackToCourseLectures}
        currentTheme={mockTheme}
      />
    );

    const breadcrumbs = screen.getByRole('navigation', { name: /Breadcrumbs/i });
    expect(breadcrumbs).toBeInTheDocument();
    expect(screen.getByText('Results Summary')).toBeInTheDocument();

    const courseQuizBtn = screen.getByRole('button', { name: /Course Quiz/i });
    expect(courseQuizBtn).toBeInTheDocument();
    fireEvent.click(courseQuizBtn);
    expect(resetQuiz).toHaveBeenCalled();
  });

  it('renders Back to Quiz Home button in QuizResultsSummary and invokes resetQuiz', () => {
    const resetQuiz = vi.fn();

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={mockQuizData}
        autoSubmitted={true}
        totalQuestions={1}
        score={1}
        resetQuiz={resetQuiz}
        currentTheme={mockTheme}
      />
    );

    const backHomeBtn = screen.getByRole('button', { name: /Back to Quiz Home/i });
    expect(backHomeBtn).toBeInTheDocument();
    fireEvent.click(backHomeBtn);
    expect(resetQuiz).toHaveBeenCalled();
  });

  it('renders Generate New Quiz button on initial screen when past quizzes exist', () => {
    const fetchOrGenerateQuiz = vi.fn();
    const mockHistory = [
      { quiz_id: 'q-past-1', score: 8, total_questions: 10, completed_at: '2026-03-01T10:00:00Z' }
    ];

    render(
      <CourseQuiz
        courseName="Machine Learning"
        lectureCount={5}
        quizData={null}
        quizLoading={false}
        quizHistory={mockHistory}
        fetchOrGenerateQuiz={fetchOrGenerateQuiz}
        currentTheme={mockTheme}
      />
    );

    const newQuizBtn = screen.getByRole('button', { name: /Generate New Quiz/i });
    expect(newQuizBtn).toBeInTheDocument();
    fireEvent.click(newQuizBtn);
    expect(fetchOrGenerateQuiz).toHaveBeenCalledWith(true, expect.any(Object));
  });

  it('renders complexity presets and allows switching to Mastery Challenge', () => {
    const updateQuizSettings = vi.fn();

    render(
      <CourseQuiz
        courseName="Machine Learning"
        lectureCount={5}
        quizData={null}
        quizLoading={false}
        updateQuizSettings={updateQuizSettings}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText('Quick Warmup')).toBeInTheDocument();
    expect(screen.getByText('Standard Exam')).toBeInTheDocument();
    expect(screen.getByText('Mastery Challenge')).toBeInTheDocument();

    // Select Mastery Challenge
    const masteryCard = screen.getByText('Mastery Challenge');
    fireEvent.click(masteryCard);
    expect(updateQuizSettings).toHaveBeenCalledWith(expect.objectContaining({
      difficulty: 'hard',
      numQuestions: 30
    }));
  });

  it('renders Untimed Practice badge when quiz is set to untimed mode', () => {
    render(
      <CourseQuiz
        courseName="Machine Learning"
        lectureCount={2}
        quizData={mockQuizData}
        timeLeft={null}
        examStarted={true}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText('Untimed Practice')).toBeInTheDocument();
  });

  it('allows customizing quiz settings via custom controls collapsible panel', () => {
    const updateQuizSettings = vi.fn();

    render(
      <CourseQuiz
        courseName="Machine Learning"
        lectureCount={5}
        quizData={null}
        quizLoading={false}
        quizSettings={{
          difficulty: 'medium',
          numQuestions: 20,
          questionTypes: 'mixed',
          timed: true,
          timeLimitMinutes: 20
        }}
        updateQuizSettings={updateQuizSettings}
        currentTheme={mockTheme}
      />
    );

    // Expand custom controls
    const customizeBtn = screen.getByRole('button', { name: /Customize Quiz Settings/i });
    expect(customizeBtn).toBeInTheDocument();
    fireEvent.click(customizeBtn);

    // Click "Hard (Mastery)" chip
    const hardChip = screen.getByText('Hard (Mastery)');
    expect(hardChip).toBeInTheDocument();
    fireEvent.click(hardChip);
    expect(updateQuizSettings).toHaveBeenCalledWith(expect.objectContaining({
      difficulty: 'hard'
    }));

    // Click "10 Questions" chip
    const tenQsChip = screen.getByText(/10 Questions/i);
    expect(tenQsChip).toBeInTheDocument();
    fireEvent.click(tenQsChip);
    expect(updateQuizSettings).toHaveBeenCalledWith(expect.objectContaining({
      numQuestions: 10
    }));
  });

  it('displays adaptive difficulty recommendation and allows starting next difficulty exam', () => {
    const fetchOrGenerateQuiz = vi.fn();

    render(
      <CourseQuiz
        courseName="Machine Learning"
        lectureCount={5}
        quizData={mockQuizData}
        quizLoading={false}
        autoSubmitted={true}
        score={1}
        totalQuestions={1} // 100% score on medium
        isCompleted={true}
        quizSettings={{
          difficulty: 'medium',
          numQuestions: 20,
          questionTypes: 'mixed',
          timed: true,
          timeLimitMinutes: 20
        }}
        fetchOrGenerateQuiz={fetchOrGenerateQuiz}
        currentTheme={mockTheme}
      />
    );

    // Should recommend Hard Exam after scoring 100% on Medium
    const startHardBtn = screen.getByRole('button', { name: /Start HARD Exam/i });
    expect(startHardBtn).toBeInTheDocument();
    fireEvent.click(startHardBtn);

    expect(fetchOrGenerateQuiz).toHaveBeenCalledWith(true, expect.objectContaining({
      difficulty: 'hard'
    }));
  });

  it('renders in-progress LMS quiz questions with null correct_index neutrally without marking Incorrect', () => {
    const inProgressQuiz = {
      course_name: 'Machine Learning',
      course_slug: 'machine-learning',
      has_answer_key: false,
      attempt_mode: 'in_progress',
      questions: [
        {
          id: 1,
          question: 'Which method reduces variance?',
          options: ['Bagging', 'Underfitting'],
          correct_index: null,
          explanation: 'Answer key not yet available (imported from in-progress LMS attempt).'
        }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={inProgressQuiz}
        quizLoading={false}
        selectedAnswers={{ 1: 0 }}
        totalQuestions={1}
        answeredCount={1}
        examStarted={true}
        isCompleted={false}
        reviewMode={true}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Answer Key Pending \(In-Progress LMS Quiz\)/i)).toBeInTheDocument();
    expect(screen.queryByText('Incorrect')).not.toBeInTheDocument();
  });

  it('renders Solve button & AI Solved badge in PastQuizzesAccordion and invokes solve mode', () => {
    const loadPastQuiz = vi.fn();
    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={null}
        quizLoading={false}
        quizHistory={[
          {
            quiz_id: 'lms_attempt_14677_cmid_3838',
            quiz_title: 'Quiz 1',
            score: 0,
            total_questions: 5,
            completed: false,
            is_original_lms: true,
            has_answer_key: false,
            attempt_mode: 'in_progress',
            ai_solved_count: 3,
            created_at: '2026-12-14T10:00:00Z'
          }
        ]}
        loadPastQuiz={loadPastQuiz}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/AI Solved 3\/5/i)).toBeInTheDocument();
    const solveBtn = screen.getByRole('button', { name: /^Manual Solve$/i });
    fireEvent.click(solveBtn);
    expect(loadPastQuiz).toHaveBeenCalledWith('lms_attempt_14677_cmid_3838', 'solve');
  });

  it('renders Interactive Solve Mode toolbar, live SSE trace, AI solution card, and Use AI Answer action', () => {
    const solveAllQuestions = vi.fn();
    const solveSingleQuestion = vi.fn();
    const selectAnswer = vi.fn();
    const applyAllAiAnswers = vi.fn();

    const quizWithAi = {
      quiz_id: 'lms_attempt_14677_cmid_3838',
      course_name: 'Machine Learning',
      has_answer_key: true,
      questions: [
        {
          id: 1,
          question: 'Which method reduces variance?',
          options: ['Bagging', 'Underfitting'],
          correct_index: 0,
          ai_solution: {
            predicted_index: 0,
            confidence: 'high',
            reasoning: 'Bagging reduces variance by averaging bootstrap models.',
            citations: [{ source_type: 'lecture', title: 'Lecture 3', ref: '12:10' }],
            model: 'Gemini 4 Neon',
            response_time_ms: 420
          }
        }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={quizWithAi}
        quizLoading={false}
        totalQuestions={1}
        answeredCount={0}
        selectedAnswers={{}}
        solveMode={true}
        aiSolvedCount={1}
        solverSteps={[{ id: 'rag', label: 'Course RAG context ready', status: 'done', detail: '1 slide deck(s) loaded' }]}
        isTraceExpanded={true}
        solveAllQuestions={solveAllQuestions}
        solveSingleQuestion={solveSingleQuestion}
        selectAnswer={selectAnswer}
        applyAllAiAnswers={applyAllAiAnswers}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Interactive Solve Mode · Untimed/i)).toBeInTheDocument();
    expect(screen.getByText(/Live AI Solver Trace \(1\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Course RAG context ready/i)).toBeInTheDocument();
    expect(screen.getByText(/AI Solved: Option \(A\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Matches Moodle Key/i)).toBeInTheDocument();
    expect(screen.getByText(/Lecture 3 · 12:10/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Use AI Answer/i }));
    expect(selectAnswer).toHaveBeenCalledWith(1, 0);

    fireEvent.click(screen.getByRole('button', { name: /Re-solve All with AI/i }));
    expect(solveAllQuestions).toHaveBeenCalledWith('lms_attempt_14677_cmid_3838', { forceResolve: true });

    fireEvent.click(screen.getByRole('button', { name: /Re-solve question with AI/i }));
    expect(solveSingleQuestion).toHaveBeenCalledWith('lms_attempt_14677_cmid_3838', 1, { forceResolve: true });
  });

  it('renders Graded vs. AI Solution summary when official key is absent and AI solutions exist', () => {
    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={{
          quiz_id: 'q_unkeyed',
          questions: [
            {
              id: 1,
              question: 'Q1',
              options: ['A', 'B'],
              correct_index: null,
              ai_solution: { predicted_index: 0, confidence: 'high', reasoning: 'Reason' }
            }
          ]
        }}
        quizLoading={false}
        autoSubmitted={true}
        score={0}
        totalQuestions={1}
        isCompleted={true}
        hasOfficialAnswerKey={false}
        aiSolvedCount={1}
        aiScore={1}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Graded vs\. AI Solution \(No Moodle Key\)/i)).toBeInTheDocument();
    expect(screen.getByText('100%')).toBeInTheDocument();
    expect(screen.getByText(/You matched 1 out of 1 AI-solved questions/i)).toBeInTheDocument();
  });

  it('supports Manual Solve, Clear Answers, and Hide AI Hints toggle in CourseQuiz', () => {
    const enterSolveMode = vi.fn();
    const clearAllAnswers = vi.fn();
    const selectAnswer = vi.fn();
    const quizWithAi = {
      quiz_id: 'lms_attempt_14677_cmid_3838',
      course_name: 'Machine Learning',
      has_answer_key: false,
      questions: [
        {
          id: 1,
          question: 'Which method reduces variance?',
          options: ['Bagging', 'Underfitting'],
          correct_index: null,
          ai_solution: {
            predicted_index: 0,
            confidence: 'high',
            reasoning: 'Bagging reduces variance.',
            citations: []
          }
        }
      ]
    };

    render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={quizWithAi}
        quizLoading={false}
        totalQuestions={1}
        answeredCount={1}
        selectedAnswers={{ 1: 0 }}
        solveMode={true}
        aiSolvedCount={1}
        enterSolveMode={enterSolveMode}
        clearAllAnswers={clearAllAnswers}
        selectAnswer={selectAnswer}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByRole('button', { name: /^Manual Solve$/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Clear Answers/i }));
    expect(clearAllAnswers).toHaveBeenCalledTimes(1);

    // Hide AI Hints hides the AI card & badge so the user can solve manually without spoilers
    expect(screen.getByText(/Bagging reduces variance\./i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Hide AI Hints/i }));
    expect(screen.queryByText(/Bagging reduces variance\./i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Show AI Hints/i })).toBeInTheDocument();

    // Options remain clickable in manual mode
    fireEvent.click(screen.getByText('Underfitting'));
    expect(selectAnswer).toHaveBeenCalledWith(1, 1);
  });

  it('lets user choose between AI Answer and Moodle Key on disagreement and toggle Grade Against key', () => {
    const selectAnswer = vi.fn();
    const quizBoth = {
      quiz_id: 'lms_both',
      course_name: 'Machine Learning',
      has_answer_key: true,
      questions: [
        {
          id: 1,
          question: 'Which method reduces variance?',
          options: ['Bagging', 'Boosting'],
          correct_index: 1,
          ai_solution: { predicted_index: 0, confidence: 'high', reasoning: 'Bagging reduces variance.' }
        }
      ]
    };

    const { rerender } = render(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={quizBoth}
        quizLoading={false}
        totalQuestions={1}
        answeredCount={1}
        selectedAnswers={{ 1: 0 }}
        solveMode={true}
        hasOfficialAnswerKey={true}
        aiSolvedCount={1}
        aiScore={1}
        score={0}
        selectAnswer={selectAnswer}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Differs from Moodle Key/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Use Moodle Key/i }));
    expect(selectAnswer).toHaveBeenCalledWith(1, 1);

    // Summary allows toggling Grade Against: AI Solved vs Moodle Key
    rerender(
      <CourseQuiz
        courseName="Machine Learning"
        quizData={quizBoth}
        quizLoading={false}
        autoSubmitted={true}
        totalQuestions={1}
        answeredCount={1}
        selectedAnswers={{ 1: 0 }}
        isCompleted={true}
        hasOfficialAnswerKey={true}
        aiSolvedCount={1}
        aiScore={1}
        score={0}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText('100%')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Moodle Key$/i }));
    expect(screen.getByText('0%')).toBeInTheDocument();
  });
});
