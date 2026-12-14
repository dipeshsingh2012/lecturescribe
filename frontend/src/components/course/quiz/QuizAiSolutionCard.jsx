import React from 'react';
import { Box, Typography, Button, Chip, IconButton, Tooltip, CircularProgress } from '@mui/material';
import { Sparkles, RotateCcw, CheckCircle2, AlertTriangle, Video, BookOpen } from 'lucide-react';
import MarkdownWithTimestamps from '../../common/MarkdownWithTimestamps';
import ResponseTimeBadge from '../../common/ResponseTimeBadge';

export default function QuizAiSolutionCard({
  question,
  quizId,
  optionLabels = ['A', 'B', 'C', 'D'],
  solveMode = false,
  solvingQuestionId = null,
  solvingQuiz = false,
  onSolveQuestion,
  onSelectAnswer,
  onTimestampClick,
  themeStyles = {}
}) {
  if (!question || !quizId) return null;

  const {
    cardBorder = 'rgba(255, 255, 255, 0.1)',
    textPrimary = '#f8fafc',
    textSecondary = '#94a3b8'
  } = themeStyles;

  const aiSol = question.ai_solution;
  const isSolvingThis = solvingQuestionId === question.id;
  const isBusy = solvingQuiz || isSolvingThis;

  if (!aiSol || !Number.isInteger(aiSol.predicted_index)) {
    return (
      <Box sx={{ mt: 2.5, p: 1.75, borderRadius: 2, bgcolor: 'rgba(168, 85, 247, 0.06)', border: '1px dashed rgba(168, 85, 247, 0.35)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1.5 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Sparkles size={16} color="#c084fc" />
          <Typography variant="caption" sx={{ color: textSecondary, fontWeight: 600 }}>
            No AI solution generated for this question yet.
          </Typography>
        </Box>
        {typeof onSolveQuestion === 'function' && (
          <Button
            size="small"
            variant="outlined"
            disabled={isBusy}
            startIcon={isSolvingThis ? <CircularProgress size={13} color="inherit" /> : <Sparkles size={13} />}
            onClick={() => onSolveQuestion(quizId, question.id, { forceResolve: true })}
            sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.75rem', borderRadius: 1.5, borderColor: 'rgba(168, 85, 247, 0.5)', color: '#c084fc' }}
          >
            {isSolvingThis ? 'Solving...' : 'Solve This Question with AI'}
          </Button>
        )}
      </Box>
    );
  }

  const predIdx = aiSol.predicted_index;
  const predLabel = optionLabels[predIdx] || String(predIdx + 1);
  const hasOfficial = Number.isInteger(question.correct_index);
  const matchesOfficial = hasOfficial && predIdx === question.correct_index;
  const conf = String(aiSol.confidence || 'medium').toUpperCase();

  return (
    <Box
      sx={{
        mt: 2.5,
        p: 2.25,
        borderRadius: 2,
        bgcolor: 'rgba(168, 85, 247, 0.08)',
        border: '1px solid rgba(168, 85, 247, 0.3)'
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1, mb: 1.25 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          <Chip
            icon={<Sparkles size={12} />}
            label={`AI Solved: Option (${predLabel})`}
            size="small"
            sx={{
              fontWeight: 800,
              fontSize: '0.74rem',
              bgcolor: 'rgba(168, 85, 247, 0.2)',
              color: '#e9d5ff',
              '& .MuiChip-icon': { color: '#c084fc', ml: '5px' }
            }}
          />
          <Chip
            label={`${conf} Confidence`}
            size="small"
            sx={{
              fontWeight: 700,
              fontSize: '0.68rem',
              bgcolor: conf === 'HIGH' ? 'rgba(34, 197, 94, 0.16)' : 'rgba(245, 158, 11, 0.16)',
              color: conf === 'HIGH' ? '#22c55e' : '#f59e0b'
            }}
          />
          {hasOfficial && (
            <Chip
              icon={matchesOfficial ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
              label={matchesOfficial ? 'Matches Moodle Key' : 'Differs from Moodle Key'}
              size="small"
              sx={{
                fontWeight: 700,
                fontSize: '0.68rem',
                bgcolor: matchesOfficial ? 'rgba(34, 197, 94, 0.15)' : 'rgba(245, 158, 11, 0.15)',
                color: matchesOfficial ? '#22c55e' : '#f59e0b'
              }}
            />
          )}
          <ResponseTimeBadge
            model={aiSol.model}
            generatedAt={aiSol.solved_at}
            ms={aiSol.response_time_ms}
            size="xs"
          />
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          {solveMode && typeof onSelectAnswer === 'function' && (
            <>
              <Button
                size="small"
                variant="contained"
                onClick={() => onSelectAnswer(question.id, predIdx)}
                sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.72rem', borderRadius: 1.5, bgcolor: '#7c3aed', color: '#fff', '&:hover': { bgcolor: '#6d28d9' } }}
              >
                Use AI Answer
              </Button>
              {hasOfficial && !matchesOfficial && (
                <Button
                  size="small"
                  variant="outlined"
                  onClick={() => onSelectAnswer(question.id, question.correct_index)}
                  sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.72rem', borderRadius: 1.5, borderColor: '#10b981', color: '#34d399', '&:hover': { borderColor: '#34d399', bgcolor: 'rgba(16, 185, 129, 0.1)' } }}
                >
                  Use Moodle Key
                </Button>
              )}
            </>
          )}
          {typeof onSolveQuestion === 'function' && (
            <Tooltip title="Re-solve this question with AI">
              <IconButton
                size="small"
                aria-label="Re-solve question with AI"
                disabled={isBusy}
                onClick={() => onSolveQuestion(quizId, question.id, { forceResolve: true })}
                sx={{ color: textSecondary, border: `1px solid ${cardBorder}` }}
              >
                {isSolvingThis ? <CircularProgress size={13} color="inherit" /> : <RotateCcw size={13} />}
              </IconButton>
            </Tooltip>
          )}
        </Box>
      </Box>

      <Typography component="div" sx={{ color: textPrimary, fontSize: '0.86rem', lineHeight: 1.55 }}>
        <MarkdownWithTimestamps
          content={aiSol.reasoning}
          text={aiSol.reasoning}
          onTimestampClick={onTimestampClick}
          onCueClick={onTimestampClick}
        />
      </Typography>

      {Array.isArray(aiSol.citations) && aiSol.citations.length > 0 && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap', mt: 1.25 }}>
          {aiSol.citations.map((cit, cIdx) => {
            const label = cit.ref ? `${cit.title} · ${cit.ref}` : cit.title;
            const isLecture = cit.source_type === 'lecture' && typeof onTimestampClick === 'function' && cit.ref;
            return (
              <Chip
                key={`${cit.title}-${cIdx}`}
                icon={cit.source_type === 'slide' ? <BookOpen size={11} /> : <Video size={11} />}
                label={label}
                size="small"
                onClick={isLecture ? () => onTimestampClick(cit.ref) : undefined}
                sx={{
                  height: 22,
                  fontSize: '0.68rem',
                  fontWeight: 600,
                  bgcolor: 'rgba(255, 255, 255, 0.06)',
                  color: textSecondary,
                  cursor: isLecture ? 'pointer' : 'default'
                }}
              />
            );
          })}
        </Box>
      )}
    </Box>
  );
}
