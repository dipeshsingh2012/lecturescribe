import React, { useState, useRef } from 'react';
import {
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  Box,
  Typography,
  Button,
  TextField,
  Alert,
  Chip,
  CircularProgress,
  Switch,
  FormControlLabel,
  IconButton,
  Divider
} from '@mui/material';
import {
  Upload,
  FileCode2,
  CheckCircle2,
  X,
  ShieldCheck,
  BookOpen,
  RotateCcw
} from 'lucide-react';
import { API_BASE } from '../../../utils/constants';
import { normalizeCourseSlug } from '../../../utils/routing';

export default function ImportLmsQuizModal({
  open,
  onClose,
  courseName = '',
  userEmail = 'anonymous',
  onImported,
  onReviewImported,
  onRetakeImported,
  themeStyles = {}
}) {
  const {
    cardBg = '#1e293b',
    cardBorder = 'rgba(255, 255, 255, 0.1)',
    primaryColor = '#6366f1',
    textPrimary = '#f8fafc',
    textSecondary = '#94a3b8'
  } = themeStyles;

  const [htmlContent, setHtmlContent] = useState('');
  const [quizTitle, setQuizTitle] = useState('');
  const [importAnswers, setImportAnswers] = useState(true);
  const [parsing, setParsing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [preview, setPreview] = useState(null);
  const [savedResult, setSavedResult] = useState(null);
  const fileInputRef = useRef(null);

  const courseSlug = normalizeCourseSlug(courseName);

  const resetState = () => {
    setHtmlContent('');
    setQuizTitle('');
    setImportAnswers(true);
    setParsing(false);
    setSaving(false);
    setError(null);
    setPreview(null);
    setSavedResult(null);
  };

  const handleClose = () => {
    resetState();
    if (typeof onClose === 'function') onClose();
  };

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    const reader = new FileReader();
    reader.onload = () => {
      const text = typeof reader.result === 'string' ? reader.result : '';
      setHtmlContent(text);
      setPreview(null);
      setSavedResult(null);
    };
    reader.onerror = () => {
      setError('Unable to read the selected HTML file.');
    };
    reader.readAsText(file);
  };

  const callImportEndpoint = async ({ save }) => {
    if (!htmlContent.trim()) {
      setError('Paste the Moodle quiz review HTML source or upload an .html file first.');
      return null;
    }
    const res = await fetch(
      `${API_BASE}/api/course/${encodeURIComponent(courseSlug || courseName)}/quiz/import-html`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          html_content: htmlContent,
          quiz_title: quizTitle.trim() || null,
          user_email: userEmail || 'anonymous',
          save,
          import_answers: importAnswers
        })
      }
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Import failed (HTTP ${res.status})`);
    }
    return data;
  };

  const handleParsePreview = async () => {
    setParsing(true);
    setError(null);
    setSavedResult(null);
    try {
      const data = await callImportEndpoint({ save: false });
      if (data) {
        setPreview(data);
        if (!quizTitle.trim() && data.quiz_title) {
          setQuizTitle(data.quiz_title);
        }
      }
    } catch (err) {
      setError(err.message || 'Failed to parse LMS quiz HTML.');
      setPreview(null);
    } finally {
      setParsing(false);
    }
  };

  const handleSaveQuiz = async () => {
    setSaving(true);
    setError(null);
    try {
      const data = await callImportEndpoint({ save: true });
      if (data) {
        setSavedResult(data);
        setPreview(data);
        if (typeof onImported === 'function') {
          await onImported(data);
        }
      }
    } catch (err) {
      setError(err.message || 'Failed to save Original LMS quiz.');
    } finally {
      setSaving(false);
    }
  };

  const previewQuestions = preview?.quiz_data?.questions || [];

  return (
    <Dialog
      open={Boolean(open)}
      onClose={handleClose}
      maxWidth="md"
      fullWidth
      PaperProps={{
        sx: {
          bgcolor: cardBg,
          color: textPrimary,
          border: `1px solid ${cardBorder}`,
          borderRadius: 3
        }
      }}
    >
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', pb: 1.5 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.25 }}>
          <FileCode2 size={20} color={primaryColor} />
          <Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Typography variant="h6" sx={{ fontWeight: 800, fontSize: '1.05rem', color: textPrimary }}>
                Import Original LMS Quiz
              </Typography>
              <Chip
                icon={<ShieldCheck size={12} />}
                label="Original LMS"
                size="small"
                sx={{
                  height: 20,
                  fontSize: '0.68rem',
                  fontWeight: 700,
                  bgcolor: 'rgba(16, 185, 129, 0.14)',
                  color: '#10b981',
                  '& .MuiChip-icon': { color: '#10b981' }
                }}
              />
            </Box>
            <Typography variant="caption" sx={{ color: textSecondary }}>
              Paste Moodle quiz review page HTML (View Source) or upload a saved .html file for {courseName}
            </Typography>
          </Box>
        </Box>
        <IconButton size="small" onClick={handleClose} sx={{ color: textSecondary }} aria-label="Close import dialog">
          <X size={18} />
        </IconButton>
      </DialogTitle>

      <Divider sx={{ borderColor: cardBorder }} />

      <DialogContent sx={{ pt: 2.5, display: 'flex', flexDirection: 'column', gap: 2 }}>
        {error && <Alert severity="error">{error}</Alert>}

        {savedResult && (
          <Alert
            severity="success"
            action={
              <Box sx={{ display: 'flex', gap: 1 }}>
                {typeof onReviewImported === 'function' && (
                  <Button
                    size="small"
                    color="inherit"
                    startIcon={<BookOpen size={13} />}
                    onClick={() => {
                      const qid = savedResult.quiz_id;
                      handleClose();
                      onReviewImported(qid);
                    }}
                  >
                    Review
                  </Button>
                )}
                {typeof onRetakeImported === 'function' && (
                  <Button
                    size="small"
                    color="inherit"
                    startIcon={<RotateCcw size={13} />}
                    onClick={() => {
                      const qid = savedResult.quiz_id;
                      handleClose();
                      onRetakeImported(qid);
                    }}
                  >
                    Retake
                  </Button>
                )}
              </Box>
            }
          >
            Saved <strong>{savedResult.quiz_title}</strong> ({savedResult.question_count} questions) as an{' '}
            <strong>Original LMS</strong> quiz!
          </Alert>
        )}

        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
          <Typography variant="body2" sx={{ fontWeight: 600, color: textPrimary }}>
            LMS Quiz HTML Source
          </Typography>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <input
              ref={fileInputRef}
              type="file"
              accept=".html,.htm,text/html"
              style={{ display: 'none' }}
              onChange={handleFileChange}
            />
            <Button
              size="small"
              variant="outlined"
              startIcon={<Upload size={14} />}
              onClick={() => fileInputRef.current?.click()}
              sx={{
                textTransform: 'none',
                fontWeight: 600,
                fontSize: '0.76rem',
                borderColor: cardBorder,
                color: textPrimary
              }}
            >
              Upload .html file
            </Button>
          </Box>
        </Box>

        <TextField
          multiline
          minRows={5}
          maxRows={8}
          fullWidth
          placeholder="Paste full HTML source from Moodle Quiz Attempt Review (Ctrl+U → Ctrl+A → Ctrl+C)..."
          value={htmlContent}
          onChange={(e) => {
            setHtmlContent(e.target.value);
            setPreview(null);
            setSavedResult(null);
            setError(null);
          }}
          InputProps={{
            sx: {
              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
              fontSize: '0.75rem',
              color: textPrimary,
              bgcolor: 'rgba(0,0,0,0.12)'
            }
          }}
        />

        <Box sx={{ display: 'flex', flexDirection: { xs: 'column', sm: 'row' }, gap: 2, alignItems: { sm: 'center' } }}>
          <TextField
            size="small"
            label="Quiz Title (auto-detected if blank)"
            value={quizTitle}
            onChange={(e) => setQuizTitle(e.target.value)}
            sx={{ flex: 1 }}
            InputLabelProps={{ sx: { color: textSecondary } }}
            InputProps={{ sx: { color: textPrimary } }}
          />
          <FormControlLabel
            control={
              <Switch
                checked={importAnswers}
                onChange={(e) => setImportAnswers(e.target.checked)}
                size="small"
              />
            }
            label={
              <Typography variant="caption" sx={{ color: textSecondary }}>
                Include my LMS answers (for Review Mode)
              </Typography>
            }
          />
        </Box>

        {preview && (
          <Box
            data-testid="lms-quiz-preview"
            sx={{
              p: 2,
              borderRadius: 2,
              border: `1px solid ${cardBorder}`,
              bgcolor: 'rgba(99, 102, 241, 0.05)'
            }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1, mb: 1.5 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                <CheckCircle2 size={16} color="#10b981" />
                <Typography variant="subtitle2" sx={{ fontWeight: 700, color: textPrimary }}>
                  {quizTitle.trim() || preview.quiz_title}
                </Typography>
                <Chip
                  label={`${preview.question_count} Questions`}
                  size="small"
                  sx={{ height: 20, fontSize: '0.7rem', fontWeight: 700, bgcolor: 'rgba(99, 102, 241, 0.14)', color: primaryColor }}
                />
                {preview.lms_meta?.grade && (
                  <Chip
                    label={preview.lms_meta.grade}
                    size="small"
                    sx={{ height: 20, fontSize: '0.7rem', fontWeight: 700, bgcolor: 'rgba(16, 185, 129, 0.14)', color: '#10b981' }}
                  />
                )}
              </Box>
              <Typography variant="caption" sx={{ color: textSecondary }}>
                Tagged as Original LMS (pattern reference ready)
              </Typography>
            </Box>

            <Box sx={{ maxHeight: 220, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 1.25, pr: 0.5 }}>
              {previewQuestions.slice(0, 6).map((q, idx) => (
                <Box key={q.id || idx} sx={{ p: 1.25, borderRadius: 1.5, bgcolor: 'rgba(255,255,255,0.03)', border: `1px solid ${cardBorder}` }}>
                  <Typography variant="body2" sx={{ fontWeight: 600, fontSize: '0.8rem', color: textPrimary, mb: 0.5 }}>
                    Q{idx + 1}. {q.question}
                  </Typography>
                  <Typography variant="caption" sx={{ color: '#10b981', fontWeight: 600 }}>
                    Correct: {q.options?.[q.correct_index] || '—'}
                  </Typography>
                </Box>
              ))}
              {previewQuestions.length > 6 && (
                <Typography variant="caption" sx={{ color: textSecondary, textAlign: 'center' }}>
                  + {previewQuestions.length - 6} more questions parsed
                </Typography>
              )}
            </Box>
          </Box>
        )}
      </DialogContent>

      <Divider sx={{ borderColor: cardBorder }} />

      <DialogActions sx={{ px: 3, py: 2, gap: 1 }}>
        <Button onClick={handleClose} sx={{ textTransform: 'none', color: textSecondary }}>
          {savedResult ? 'Done' : 'Cancel'}
        </Button>
        <Button
          variant="outlined"
          onClick={handleParsePreview}
          disabled={parsing || saving || !htmlContent.trim()}
          startIcon={parsing ? <CircularProgress size={14} color="inherit" /> : <FileCode2 size={14} />}
          sx={{
            textTransform: 'none',
            fontWeight: 700,
            borderColor: cardBorder,
            color: textPrimary
          }}
        >
          {parsing ? 'Parsing...' : 'Parse & Preview'}
        </Button>
        <Button
          variant="contained"
          onClick={handleSaveQuiz}
          disabled={saving || parsing || !htmlContent.trim()}
          startIcon={saving ? <CircularProgress size={14} color="inherit" /> : <ShieldCheck size={14} />}
          sx={{
            textTransform: 'none',
            fontWeight: 700,
            bgcolor: primaryColor,
            '&:hover': { bgcolor: primaryColor, opacity: 0.9 }
          }}
        >
          {saving ? 'Saving...' : 'Save Original LMS Quiz'}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
