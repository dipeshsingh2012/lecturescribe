import React from 'react';
import { Box, Typography, Button, Chip, CircularProgress, Paper } from '@mui/material';
import { Sparkles, CheckCheck, Edit3, Square, Eye, EyeOff, RotateCcw } from 'lucide-react';

export default function QuizSolverToolbar({
  quizId,
  solveMode = false,
  reviewMode = false,
  totalQuestions = 0,
  answeredCount = 0,
  aiSolvedCount = 0,
  solvingQuiz = false,
  hideAiHints = false,
  hasMoodleKey = false,
  activeKeySource = 'ai',
  onChangeKeySource,
  onToggleHideAiHints,
  onClearAllAnswers,
  onSolveAll,
  onCancelSolve,
  onEnterSolveMode,
  onApplyAllAiAnswers,
  themeStyles = {}
}) {
  if (!quizId) return null;

  const {
    cardBg = '#1e293b',
    cardBorder = 'rgba(255, 255, 255, 0.1)',
    primaryColor = '#6366f1',
    textPrimary = '#f8fafc',
    textSecondary = '#94a3b8'
  } = themeStyles;

  const allSolved = totalQuestions > 0 && aiSolvedCount >= totalQuestions;
  const showKeySwitch = hasMoodleKey && aiSolvedCount > 0 && typeof onChangeKeySource === 'function';

  return (
    <Paper
      elevation={0}
      sx={{
        mb: 2.5,
        p: { xs: 1.5, sm: 2 },
        borderRadius: 2.5,
        bgcolor: cardBg,
        border: `1px solid ${solveMode ? primaryColor : cardBorder}`,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: 1.5
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
        <Chip
          label={solveMode ? 'Interactive Solve Mode · Untimed' : reviewMode ? 'Archived Quiz · Review' : 'Practice Quiz'}
          size="small"
          sx={{ fontWeight: 700, fontSize: '0.73rem', bgcolor: solveMode ? 'rgba(99, 102, 241, 0.18)' : 'rgba(148, 163, 184, 0.14)', color: solveMode ? primaryColor : textPrimary }}
        />
        {aiSolvedCount > 0 && (
          <Chip
            icon={<Sparkles size={12} />}
            label={`AI Solved: ${aiSolvedCount}/${totalQuestions}`}
            size="small"
            sx={{ fontWeight: 700, fontSize: '0.73rem', bgcolor: 'rgba(168, 85, 247, 0.15)', color: '#c084fc', '& .MuiChip-icon': { color: '#c084fc', ml: '5px' } }}
          />
        )}
        <Typography variant="caption" sx={{ color: textSecondary }}>
          {solveMode
            ? 'Solve manually by clicking options, or use Course-RAG AI (auto-selects answers).'
            : 'Choose Manual Solve to edit answers yourself, or Solve All with AI.'}
        </Typography>
      </Box>

      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
        {showKeySwitch && (
          <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5, px: 0.75, py: 0.25, borderRadius: 1.5, border: `1px solid ${cardBorder}` }}>
            <Typography variant="caption" sx={{ color: textSecondary, fontWeight: 700, mr: 0.5 }}>Compare Key:</Typography>
            <Button
              size="small"
              variant={activeKeySource === 'ai' ? 'contained' : 'text'}
              onClick={() => onChangeKeySource('ai')}
              sx={{ textTransform: 'none', fontSize: '0.7rem', fontWeight: 700, minWidth: 0, px: 1, py: 0.2, bgcolor: activeKeySource === 'ai' ? '#7c3aed' : 'transparent', color: activeKeySource === 'ai' ? '#fff' : textSecondary }}
            >
              AI Key
            </Button>
            <Button
              size="small"
              variant={activeKeySource === 'moodle' ? 'contained' : 'text'}
              onClick={() => onChangeKeySource('moodle')}
              sx={{ textTransform: 'none', fontSize: '0.7rem', fontWeight: 700, minWidth: 0, px: 1, py: 0.2, bgcolor: activeKeySource === 'moodle' ? '#059669' : 'transparent', color: activeKeySource === 'moodle' ? '#fff' : textSecondary }}
            >
              Moodle Key
            </Button>
          </Box>
        )}
        {typeof onEnterSolveMode === 'function' && (
          <Button
            size="small"
            variant={solveMode ? 'contained' : 'outlined'}
            startIcon={<Edit3 size={14} />}
            onClick={onEnterSolveMode}
            sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.76rem', borderRadius: 1.5, ...(solveMode ? { bgcolor: primaryColor, color: '#fff', '&:hover': { bgcolor: primaryColor, opacity: 0.9 } } : { borderColor: primaryColor, color: primaryColor }) }}
          >
            Manual Solve
          </Button>
        )}

        {solveMode && answeredCount > 0 && typeof onClearAllAnswers === 'function' && (
          <Button
            size="small"
            variant="outlined"
            startIcon={<RotateCcw size={13} />}
            onClick={onClearAllAnswers}
            sx={{ textTransform: 'none', fontWeight: 600, fontSize: '0.75rem', borderRadius: 1.5, borderColor: cardBorder, color: textSecondary, '&:hover': { borderColor: textPrimary, color: textPrimary } }}
          >
            Clear Answers
          </Button>
        )}

        {aiSolvedCount > 0 && typeof onToggleHideAiHints === 'function' && (
          <Button
            size="small"
            variant="outlined"
            startIcon={hideAiHints ? <Eye size={13} /> : <EyeOff size={13} />}
            onClick={onToggleHideAiHints}
            sx={{ textTransform: 'none', fontWeight: 600, fontSize: '0.75rem', borderRadius: 1.5, borderColor: cardBorder, color: textSecondary, '&:hover': { borderColor: '#c084fc', color: '#c084fc' } }}
          >
            {hideAiHints ? 'Show AI Hints' : 'Hide AI Hints'}
          </Button>
        )}

        {solveMode && aiSolvedCount > 0 && typeof onApplyAllAiAnswers === 'function' && (
          <Button
            size="small"
            variant="outlined"
            startIcon={<CheckCheck size={14} />}
            onClick={onApplyAllAiAnswers}
            sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.76rem', borderRadius: 1.5, borderColor: '#a855f7', color: '#c084fc', '&:hover': { borderColor: '#c084fc', bgcolor: 'rgba(168, 85, 247, 0.1)' } }}
          >
            Apply AI Answers
          </Button>
        )}

        {solvingQuiz ? (
          <Button
            size="small"
            variant="outlined"
            color="warning"
            startIcon={<Square size={13} />}
            onClick={onCancelSolve}
            sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.76rem', borderRadius: 1.5 }}
          >
            Cancel AI Solve
          </Button>
        ) : (
          typeof onSolveAll === 'function' && (
            <Button
              size="small"
              variant="contained"
              startIcon={<Sparkles size={14} />}
              onClick={() => onSolveAll(quizId, { forceResolve: allSolved })}
              sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.76rem', borderRadius: 1.5, bgcolor: '#7c3aed', color: '#fff', '&:hover': { bgcolor: '#6d28d9' } }}
            >
              {allSolved ? 'Re-solve All with AI' : 'Solve All with AI'}
            </Button>
          )
        )}

        {solvingQuiz && <CircularProgress size={16} sx={{ color: '#c084fc' }} />}
      </Box>
    </Paper>
  );
}
