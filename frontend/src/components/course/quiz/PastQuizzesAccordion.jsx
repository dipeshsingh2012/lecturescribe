import React from 'react';
import {
  Box,
  Typography,
  Button,
  IconButton,
  Chip,
  Tooltip,
  Accordion,
  AccordionSummary,
  AccordionDetails,
  CircularProgress
} from '@mui/material';
import {
  Award,
  ChevronDown,
  RotateCcw,
  BookOpen,
  Trash2,
  ShieldCheck,
  Upload,
  Sparkles,
  Edit3
} from 'lucide-react';

export default function PastQuizzesAccordion({
  quizHistory = [],
  historyLoading = false,
  pastQuizzesOpen,
  setPastQuizzesOpen,
  fetchQuizHistory,
  loadPastQuiz,
  handleDeleteQuiz,
  deletingQuizId,
  totalQuestions,
  setReviewingQuestions,
  setShowSummaryView,
  setCurrentIdx,
  onOpenImportModal,
  onGenerateSimilar,
  themeStyles = {}
}) {
  if (!quizHistory || quizHistory.length === 0) return null;

  const {
    cardBg = '#1e293b',
    cardBorder = 'rgba(255, 255, 255, 0.1)',
    primaryColor = '#6366f1',
    textPrimary = '#f8fafc',
    textSecondary = '#94a3b8',
    cardShadow = '0 2px 12px rgba(0,0,0,0.06)'
  } = themeStyles;

  return (
    <Accordion
      expanded={pastQuizzesOpen}
      onChange={(_, isExpanded) => setPastQuizzesOpen(isExpanded)}
      slotProps={{ transition: { unmountOnExit: false } }}
      elevation={0}
      sx={{
        mb: 3,
        width: '100%',
        borderRadius: '12px !important',
        bgcolor: cardBg,
        border: `1px solid ${cardBorder}`,
        '&:before': { display: 'none' },
        overflow: 'hidden',
        boxShadow: cardShadow
      }}
    >
      <AccordionSummary
        expandIcon={<ChevronDown size={18} color={textSecondary} />}
        sx={{
          px: { xs: 2, sm: 2.5 },
          minHeight: 48,
          '&.Mui-expanded': { minHeight: 48, borderBottom: `1px solid ${cardBorder}` }
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', pr: 1 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
            <Award size={18} color={primaryColor} />
            <Typography variant="subtitle2" sx={{ fontWeight: 800, color: textPrimary, fontSize: '0.9rem' }}>
              Past Course Quizzes
            </Typography>
            <Chip
              label={`${quizHistory.length} attempt${quizHistory.length === 1 ? '' : 's'}`}
              size="small"
              sx={{
                height: 20,
                fontSize: '0.7rem',
                fontWeight: 700,
                bgcolor: 'rgba(99, 102, 241, 0.12)',
                color: primaryColor
              }}
            />
          </Box>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            {typeof onOpenImportModal === 'function' && (
              <Button
                size="small"
                variant="outlined"
                startIcon={<Upload size={13} />}
                onClick={(e) => {
                  e.stopPropagation();
                  onOpenImportModal();
                }}
                sx={{
                  textTransform: 'none',
                  fontSize: '0.72rem',
                  fontWeight: 700,
                  py: 0.35,
                  px: 1.25,
                  borderRadius: 1.5,
                  borderColor: cardBorder,
                  color: textPrimary,
                  '&:hover': { borderColor: primaryColor, color: primaryColor }
                }}
              >
                Import LMS Quiz
              </Button>
            )}
            {typeof fetchQuizHistory === 'function' && (
              <IconButton
                size="small"
                onClick={(e) => {
                  e.stopPropagation();
                  fetchQuizHistory();
                }}
                disabled={historyLoading}
                sx={{ color: textSecondary, mr: 0.5 }}
                title="Refresh history"
              >
                {historyLoading ? <CircularProgress size={13} color="inherit" /> : <RotateCcw size={13} />}
              </IconButton>
            )}
          </Box>
        </Box>
      </AccordionSummary>

      <AccordionDetails sx={{ p: { xs: 2, sm: 2.5 }, pt: 2 }}>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
          {quizHistory.map((run, idx) => {
            const pct = run.total_questions > 0 ? Math.round((run.score / run.total_questions) * 100) : 0;
            const dateStr = run.created_at
              ? new Date(run.created_at).toLocaleDateString(undefined, {
                  month: 'short',
                  day: 'numeric',
                  hour: '2-digit',
                  minute: '2-digit'
                })
              : `Quiz #${quizHistory.length - idx}`;
            return (
              <Box
                key={run.quiz_id || idx}
                sx={{
                  p: 2,
                  borderRadius: 2,
                  bgcolor: 'rgba(255, 255, 255, 0.03)',
                  border: `1px solid ${cardBorder}`,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: 1.5
                }}
              >
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.25, flexWrap: 'wrap' }}>
                    <Typography variant="body2" sx={{ fontWeight: 700, color: textPrimary }}>
                      {run.quiz_title ? `${run.quiz_title}` : dateStr}
                    </Typography>
                    {(run.is_original_lms || run.source === 'original_lms') ? (
                      <Chip
                        icon={<ShieldCheck size={11} />}
                        label={run.source_label || 'Original LMS'}
                        size="small"
                        sx={{
                          height: 19,
                          fontSize: '0.64rem',
                          fontWeight: 800,
                          letterSpacing: '0.3px',
                          bgcolor: 'rgba(16, 185, 129, 0.15)',
                          color: '#10b981',
                          '& .MuiChip-icon': { color: '#10b981', ml: '4px' }
                        }}
                      />
                    ) : run.source === 'ai_lms_pattern' ? (
                      <Chip
                        icon={<Sparkles size={11} />}
                        label={run.source_label || 'LMS Pattern'}
                        size="small"
                        sx={{
                          height: 19,
                          fontSize: '0.64rem',
                          fontWeight: 800,
                          letterSpacing: '0.3px',
                          bgcolor: 'rgba(99, 102, 241, 0.15)',
                          color: primaryColor,
                          '& .MuiChip-icon': { color: primaryColor, ml: '4px' }
                        }}
                      />
                    ) : run.difficulty && (
                      <Chip
                        label={run.difficulty.toUpperCase()}
                        size="small"
                        sx={{
                          height: 18,
                          fontSize: '0.62rem',
                          fontWeight: 800,
                          letterSpacing: '0.5px',
                          bgcolor:
                            run.difficulty === 'easy'
                              ? 'rgba(34, 197, 94, 0.15)'
                              : run.difficulty === 'hard'
                              ? 'rgba(239, 68, 68, 0.15)'
                              : 'rgba(245, 158, 11, 0.15)',
                          color:
                            run.difficulty === 'easy'
                              ? '#22c55e'
                              : run.difficulty === 'hard'
                              ? '#ef4444'
                              : '#f59e0b'
                        }}
                      />
                    )}
                    {run.quiz_title && (
                      <Typography variant="caption" sx={{ color: textSecondary }}>
                        • {dateStr}
                      </Typography>
                    )}
                  </Box>
                  <Typography variant="caption" sx={{ color: textSecondary }}>
                    {run.total_questions || totalQuestions} Questions • {run.completed ? 'Completed' : 'In Progress'}
                  </Typography>
                </Box>

                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                  {(run.has_answer_key === false || run.attempt_mode === 'in_progress') ? (
                    <Chip
                      label="In Progress · No Key"
                      size="small"
                      sx={{
                        fontWeight: 700,
                        fontSize: '0.75rem',
                        bgcolor: 'rgba(99, 102, 241, 0.15)',
                        color: primaryColor
                      }}
                    />
                  ) : (
                    <Chip
                      label={`${run.score} / ${run.total_questions || totalQuestions} (${pct}%)`}
                      size="small"
                      sx={{
                        fontWeight: 700,
                        fontSize: '0.75rem',
                        bgcolor: pct >= 70 ? 'rgba(34, 197, 94, 0.15)' : 'rgba(245, 158, 11, 0.15)',
                        color: pct >= 70 ? '#22c55e' : '#f59e0b'
                      }}
                    />
                  )}
                  {run.ai_solved_count > 0 && (
                    <Chip
                      icon={<Sparkles size={11} />}
                      label={`AI Solved ${run.ai_solved_count}/${run.total_questions || totalQuestions}`}
                      size="small"
                      sx={{
                        fontWeight: 700,
                        fontSize: '0.7rem',
                        bgcolor: 'rgba(168, 85, 247, 0.15)',
                        color: '#c084fc',
                        '& .MuiChip-icon': { color: '#c084fc', ml: '4px' }
                      }}
                    />
                  )}

                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                    {(run.is_original_lms || run.source === 'original_lms') && typeof onGenerateSimilar === 'function' && (
                      <Tooltip title="Generate a fresh AI quiz modeled on this Original LMS quiz's style and difficulty">
                        <Button
                          size="small"
                          variant="outlined"
                          aria-label="Generate Similar"
                          onClick={() => onGenerateSimilar(run.quiz_id)}
                          startIcon={<Sparkles size={13} />}
                          sx={{
                            textTransform: 'none',
                            fontSize: '0.74rem',
                            fontWeight: 700,
                            borderRadius: 1.5,
                            borderColor: 'rgba(16, 185, 129, 0.45)',
                            color: '#10b981',
                            '&:hover': { borderColor: '#10b981', bgcolor: 'rgba(16, 185, 129, 0.08)' }
                          }}
                        >
                          Generate Similar
                        </Button>
                      </Tooltip>
                    )}
                    {typeof loadPastQuiz === 'function' && (
                      <Tooltip title="Open in editable Manual Solve mode (or run Course-RAG AI inside)">
                        <Button
                          size="small"
                          aria-label="Manual Solve"
                          variant={run.has_answer_key === false || run.attempt_mode === 'in_progress' ? 'contained' : 'outlined'}
                          onClick={() => {
                            loadPastQuiz(run.quiz_id, 'solve');
                            setReviewingQuestions(false);
                            setShowSummaryView(false);
                            setCurrentIdx(0);
                          }}
                          startIcon={<Edit3 size={13} />}
                          sx={{
                            textTransform: 'none',
                            fontSize: '0.75rem',
                            fontWeight: 700,
                            borderRadius: 1.5,
                            ...(run.has_answer_key === false || run.attempt_mode === 'in_progress'
                              ? {
                                  bgcolor: '#7c3aed',
                                  color: '#fff',
                                  '&:hover': { bgcolor: '#6d28d9' }
                                }
                              : {
                                  borderColor: 'rgba(168, 85, 247, 0.45)',
                                  color: '#c084fc',
                                  '&:hover': { borderColor: '#c084fc', bgcolor: 'rgba(168, 85, 247, 0.08)' }
                                })
                          }}
                        >
                          Manual Solve
                        </Button>
                      </Tooltip>
                    )}
                    {typeof loadPastQuiz === 'function' && (
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={() => {
                          loadPastQuiz(run.quiz_id, false);
                          setReviewingQuestions(true);
                          setShowSummaryView(false);
                          setCurrentIdx(0);
                        }}
                        startIcon={<BookOpen size={13} />}
                        sx={{
                          textTransform: 'none',
                          fontSize: '0.75rem',
                          fontWeight: 600,
                          borderRadius: 1.5,
                          borderColor: cardBorder,
                          color: textPrimary,
                          '&:hover': { borderColor: primaryColor, color: primaryColor }
                        }}
                      >
                        Review
                      </Button>
                    )}
                    {typeof loadPastQuiz === 'function' && (
                      <Button
                        size="small"
                        variant="contained"
                        onClick={() => {
                          loadPastQuiz(run.quiz_id, true);
                          setShowSummaryView(false);
                          setCurrentIdx(0);
                        }}
                        startIcon={<RotateCcw size={13} />}
                        sx={{
                          textTransform: 'none',
                          fontSize: '0.75rem',
                          fontWeight: 600,
                          borderRadius: 1.5,
                          bgcolor: primaryColor,
                          color: '#fff',
                          '&:hover': { bgcolor: primaryColor, opacity: 0.9 }
                        }}
                      >
                        Replay
                      </Button>
                    )}
                    <Tooltip title="Delete quiz attempt">
                      <IconButton
                        size="small"
                        aria-label="Delete quiz attempt"
                        onClick={() => handleDeleteQuiz(run.quiz_id)}
                        disabled={deletingQuizId === run.quiz_id}
                        sx={{
                          color: 'rgba(239, 68, 68, 0.75)',
                          '&:hover': { color: '#ef4444', bgcolor: 'rgba(239, 68, 68, 0.1)' }
                        }}
                      >
                        {deletingQuizId === run.quiz_id ? (
                          <CircularProgress size={13} color="inherit" />
                        ) : (
                          <Trash2 size={14} />
                        )}
                      </IconButton>
                    </Tooltip>
                  </Box>
                </Box>
              </Box>
            );
          })}
        </Box>
      </AccordionDetails>
    </Accordion>
  );
}
