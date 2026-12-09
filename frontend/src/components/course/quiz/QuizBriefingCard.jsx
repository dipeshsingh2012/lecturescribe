import React from 'react';
import {
  Box,
  Typography,
  Button,
  Chip,
  Alert,
  MenuItem,
  Select,
  FormControl,
  InputLabel
} from '@mui/material';
import {
  Award,
  Sparkles,
  Clock,
  BookOpen,
  AlertTriangle,
  Play,
  RotateCcw,
  Sliders,
  ShieldCheck
} from 'lucide-react';
import QuizSettingsSelector from './QuizSettingsSelector';
import ResponseTimeBadge from '../../common/ResponseTimeBadge';

export default function QuizBriefingCard({
  courseName,
  lectureCount = 0,
  totalQuestions = 0,
  calcTotalMarks = 0,
  quizError = null,
  fetchOrGenerateQuiz,
  handleStartExam,
  isInitialEmptyState = false,
  hasPastQuizzes = false,
  originalLmsQuizzes = [],
  quizSettings = {
    difficulty: 'medium',
    numQuestions: 20,
    questionTypes: 'mixed',
    timed: true,
    timeLimitMinutes: 20,
    generationMode: 'ai_curated',
    referenceQuizId: 'all'
  },
  onUpdateSettings,
  handleBackToOverview,
  responseTimeMs = null,
  model = null,
  generatedAt = null,
  cached = false,
  requestId = null,
  themeStyles = {}
}) {
  const {
    cardBg = '#1e293b',
    cardBorder = 'rgba(255, 255, 255, 0.1)',
    primaryColor = '#6366f1',
    textPrimary = '#f8fafc',
    textSecondary = '#94a3b8',
    cardShadow = '0 8px 32px rgba(0, 0, 0, 0.25)'
  } = themeStyles;

  if (isInitialEmptyState) {
    return (
      <Box
        sx={{
          maxWidth: 720,
          mx: 'auto',
          p: { xs: 3, sm: 4.5 },
          borderRadius: 3,
          bgcolor: cardBg,
          border: `1px solid ${cardBorder}`,
          textAlign: 'center',
          boxShadow: cardShadow
        }}
      >
        <Box
          sx={{
            width: 68,
            height: 68,
            borderRadius: '50%',
            bgcolor: 'rgba(99, 102, 241, 0.15)',
            color: primaryColor,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            mx: 'auto',
            mb: 2.5
          }}
        >
          <Award size={38} />
        </Box>
        <Typography variant="h5" sx={{ fontWeight: 800, color: textPrimary, mb: 1 }}>
          {courseName} Comprehensive Quiz
        </Typography>
        <Typography variant="body2" sx={{ color: textSecondary, mb: 2, lineHeight: 1.6, maxWidth: 540, mx: 'auto' }}>
          Test your overall knowledge across all {lectureCount > 0 ? lectureCount : ''} lectures in this course.
          Configure the complexity, volume, and time limit to match your study goals.
        </Typography>

        {/* Dual-Path Generation Mode Selector (shown when Original LMS quizzes exist) */}
        {originalLmsQuizzes.length > 0 && (
          <Box
            data-testid="quiz-generation-mode-selector"
            sx={{
              mb: 2.5,
              p: 2,
              borderRadius: 2.5,
              bgcolor: 'rgba(99, 102, 241, 0.05)',
              border: `1px solid ${cardBorder}`,
              textAlign: 'left'
            }}
          >
            <Typography variant="caption" sx={{ fontWeight: 800, color: textSecondary, letterSpacing: '0.5px', textTransform: 'uppercase', display: 'block', mb: 1.25 }}>
              Generation Path
            </Typography>
            <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 1.25 }}>
              <Button
                variant={quizSettings?.generationMode === 'lms_pattern' ? 'contained' : 'outlined'}
                onClick={() => onUpdateSettings && onUpdateSettings({
                  generationMode: 'lms_pattern',
                  referenceQuizId: quizSettings?.referenceQuizId || originalLmsQuizzes[0]?.quiz_id || 'all'
                })}
                startIcon={<ShieldCheck size={15} />}
                sx={{
                  justifyContent: 'flex-start',
                  textTransform: 'none',
                  fontWeight: 700,
                  fontSize: '0.8rem',
                  py: 1.1,
                  px: 1.5,
                  borderRadius: 2,
                  bgcolor: quizSettings?.generationMode === 'lms_pattern' ? '#10b981' : 'transparent',
                  borderColor: quizSettings?.generationMode === 'lms_pattern' ? '#10b981' : cardBorder,
                  color: quizSettings?.generationMode === 'lms_pattern' ? '#fff' : textPrimary,
                  '&:hover': {
                    bgcolor: quizSettings?.generationMode === 'lms_pattern' ? '#059669' : 'rgba(16, 185, 129, 0.08)',
                    borderColor: '#10b981'
                  }
                }}
              >
                Match Original LMS Pattern
              </Button>
              <Button
                variant={quizSettings?.generationMode !== 'lms_pattern' ? 'contained' : 'outlined'}
                onClick={() => onUpdateSettings && onUpdateSettings({ generationMode: 'ai_curated' })}
                startIcon={<Sparkles size={15} />}
                sx={{
                  justifyContent: 'flex-start',
                  textTransform: 'none',
                  fontWeight: 700,
                  fontSize: '0.8rem',
                  py: 1.1,
                  px: 1.5,
                  borderRadius: 2,
                  bgcolor: quizSettings?.generationMode !== 'lms_pattern' ? primaryColor : 'transparent',
                  borderColor: quizSettings?.generationMode !== 'lms_pattern' ? primaryColor : cardBorder,
                  color: quizSettings?.generationMode !== 'lms_pattern' ? '#fff' : textPrimary,
                  '&:hover': {
                    bgcolor: quizSettings?.generationMode !== 'lms_pattern' ? primaryColor : 'rgba(99, 102, 241, 0.08)',
                    borderColor: primaryColor
                  }
                }}
              >
                Standard AI Curated
              </Button>
            </Box>

            {quizSettings?.generationMode === 'lms_pattern' && (
              <FormControl size="small" fullWidth sx={{ mt: 1.75 }}>
                <InputLabel sx={{ color: textSecondary }}>Reference Original LMS Quiz</InputLabel>
                <Select
                  label="Reference Original LMS Quiz"
                  value={quizSettings?.referenceQuizId || 'all'}
                  onChange={(e) => onUpdateSettings && onUpdateSettings({ referenceQuizId: e.target.value })}
                  sx={{ color: textPrimary, borderRadius: 1.5 }}
                >
                  <MenuItem value="all">
                    All Original LMS Quizzes ({originalLmsQuizzes.length})
                  </MenuItem>
                  {originalLmsQuizzes.map((lq) => (
                    <MenuItem key={lq.quiz_id} value={lq.quiz_id}>
                      {lq.quiz_title || lq.quiz_id} ({lq.total_questions || 0} Qs)
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            )}
          </Box>
        )}

        {/* Interactive Complexity & Quiz Settings Controls */}
        <QuizSettingsSelector
          settings={quizSettings}
          onUpdateSettings={onUpdateSettings}
          themeStyles={themeStyles}
        />

        {quizError && (
          <Alert severity="error" sx={{ mb: 3, textAlign: 'left' }}>
            {quizError}
          </Alert>
        )}

        <Button
          variant="contained"
          size="large"
          onClick={() => fetchOrGenerateQuiz && fetchOrGenerateQuiz(true, quizSettings)}
          startIcon={quizSettings?.generationMode === 'lms_pattern' ? <ShieldCheck size={18} /> : <Sparkles size={18} />}
          sx={{
            bgcolor: quizSettings?.generationMode === 'lms_pattern' ? '#10b981' : primaryColor,
            color: '#fff',
            fontWeight: 700,
            textTransform: 'none',
            px: 4,
            py: 1.4,
            borderRadius: 2.5,
            fontSize: '0.95rem',
            boxShadow: quizSettings?.generationMode === 'lms_pattern'
              ? '0 4px 14px rgba(16, 185, 129, 0.35)'
              : '0 4px 14px rgba(99, 102, 241, 0.4)',
            '&:hover': {
              bgcolor: quizSettings?.generationMode === 'lms_pattern' ? '#059669' : primaryColor,
              opacity: 0.92
            }
          }}
        >
          {quizSettings?.generationMode === 'lms_pattern'
            ? 'Generate LMS-Pattern Quiz'
            : (hasPastQuizzes ? 'Generate New Quiz' : 'Generate Course Quiz')}
        </Button>
      </Box>
    );
  }

  const isTimed = quizSettings?.timed !== false;
  const durationLabel = isTimed ? `${quizSettings?.timeLimitMinutes || totalQuestions || 30} Minutes` : 'Untimed Practice';

  return (
    <Box
      sx={{
        maxWidth: 720,
        mx: 'auto',
        p: { xs: 3, sm: 5 },
        borderRadius: 3,
        bgcolor: cardBg,
        border: `1px solid ${cardBorder}`,
        textAlign: 'center',
        boxShadow: cardShadow
      }}
    >
      <Box
        sx={{
          width: 72,
          height: 72,
          borderRadius: '50%',
          bgcolor: 'rgba(99, 102, 241, 0.15)',
          color: primaryColor,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          mx: 'auto',
          mb: 2.5
        }}
      >
        <Award size={40} />
      </Box>

      <Typography variant="h5" sx={{ fontWeight: 800, color: textPrimary, mb: 1 }}>
        {courseName} Comprehensive Exam
      </Typography>
      {Boolean(responseTimeMs || model || generatedAt) && (
        <Box sx={{ display: 'flex', justifyContent: 'center', mb: 1.5 }}>
          <ResponseTimeBadge
            model={model}
            generatedAt={generatedAt}
            ms={responseTimeMs}
            cached={cached}
            requestId={requestId}
            size="sm"
            prefix="Generated in "
          />
        </Box>
      )}
      <Typography variant="body2" sx={{ color: textSecondary, mb: 3.5, lineHeight: 1.6, maxWidth: 520, mx: 'auto' }}>
        The exam covers key theories, formulas, and proofs across all {lectureCount > 0 ? lectureCount : ''} lectures.
        {isTimed
          ? ` The ${durationLabel} timer will begin only when you click Start Exam below.`
          : ' You are in untimed practice mode. Complete questions at your own pace.'}
      </Typography>

      {/* 4 Feature Pill Grid */}
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' },
          gap: 1.5,
          mb: 3.5,
          textAlign: 'left'
        }}
      >
        <Box sx={{ p: 2, borderRadius: 2, bgcolor: 'rgba(255, 255, 255, 0.03)', border: `1px solid ${cardBorder}`, display: 'flex', alignItems: 'center', gap: 1.5 }}>
          <Clock size={20} color={primaryColor} />
          <Box>
            <Typography variant="caption" sx={{ color: textSecondary, display: 'block', fontWeight: 600 }}>Duration</Typography>
            <Typography variant="subtitle2" sx={{ fontWeight: 700, color: textPrimary }}>{durationLabel}</Typography>
          </Box>
        </Box>

        <Box sx={{ p: 2, borderRadius: 2, bgcolor: 'rgba(255, 255, 255, 0.03)', border: `1px solid ${cardBorder}`, display: 'flex', alignItems: 'center', gap: 1.5 }}>
          <BookOpen size={20} color={primaryColor} />
          <Box>
            <Typography variant="caption" sx={{ color: textSecondary, display: 'block', fontWeight: 600 }}>Total Questions</Typography>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Typography variant="subtitle2" sx={{ fontWeight: 700, color: textPrimary }}>{totalQuestions} Questions</Typography>
              {quizSettings?.difficulty && (
                <Chip
                  label={quizSettings.difficulty.toUpperCase()}
                  size="small"
                  sx={{
                    height: 18,
                    fontSize: '0.62rem',
                    fontWeight: 800,
                    bgcolor:
                      quizSettings.difficulty === 'easy'
                        ? 'rgba(34, 197, 94, 0.15)'
                        : quizSettings.difficulty === 'hard'
                        ? 'rgba(239, 68, 68, 0.15)'
                        : 'rgba(245, 158, 11, 0.15)',
                    color:
                      quizSettings.difficulty === 'easy'
                        ? '#22c55e'
                        : quizSettings.difficulty === 'hard'
                        ? '#ef4444'
                        : '#f59e0b'
                  }}
                />
              )}
            </Box>
          </Box>
        </Box>

        <Box sx={{ p: 2, borderRadius: 2, bgcolor: 'rgba(255, 255, 255, 0.03)', border: `1px solid ${cardBorder}`, display: 'flex', alignItems: 'center', gap: 1.5 }}>
          <Award size={20} color="#10b981" />
          <Box>
            <Typography variant="caption" sx={{ color: textSecondary, display: 'block', fontWeight: 600 }}>Marking Scheme</Typography>
            <Typography variant="subtitle2" sx={{ fontWeight: 700, color: textPrimary }}>0.5 Mark each ({calcTotalMarks} Total)</Typography>
          </Box>
        </Box>

        <Box sx={{ p: 2, borderRadius: 2, bgcolor: 'rgba(255, 255, 255, 0.03)', border: `1px solid ${cardBorder}`, display: 'flex', alignItems: 'center', gap: 1.5 }}>
          <AlertTriangle size={20} color="#f59e0b" />
          <Box>
            <Typography variant="caption" sx={{ color: textSecondary, display: 'block', fontWeight: 600 }}>Format & Mode</Typography>
            <Typography variant="subtitle2" sx={{ fontWeight: 700, color: textPrimary }}>
              {quizSettings?.questionTypes === 'mcq'
                ? 'MCQ Only'
                : quizSettings?.questionTypes === 'fill_in_the_blank'
                ? 'Fill-in-Blank'
                : 'MCQ & Fill-in Mix'}
              {isTimed ? ' • Auto-submits' : ' • Self-Paced'}
            </Typography>
          </Box>
        </Box>
      </Box>

      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
        <Button
          variant="contained"
          size="large"
          onClick={handleStartExam}
          startIcon={<Play size={20} />}
          sx={{
            bgcolor: primaryColor,
            color: '#fff',
            fontWeight: 800,
            textTransform: 'none',
            px: 5,
            py: 1.5,
            borderRadius: 2.5,
            fontSize: '1rem',
            boxShadow: '0 4px 18px rgba(99, 102, 241, 0.45)',
            '&:hover': { bgcolor: primaryColor, opacity: 0.9 }
          }}
        >
          Start Exam
        </Button>

        {typeof handleBackToOverview === 'function' && (
          <Button
            variant="outlined"
            size="large"
            onClick={handleBackToOverview}
            startIcon={<RotateCcw size={18} />}
            sx={{
              textTransform: 'none',
              fontWeight: 700,
              borderRadius: 2.5,
              borderColor: cardBorder,
              color: textSecondary,
              '&:hover': { borderColor: primaryColor, color: primaryColor }
            }}
          >
            Reconfigure Settings
          </Button>
        )}
      </Box>
    </Box>
  );
}
