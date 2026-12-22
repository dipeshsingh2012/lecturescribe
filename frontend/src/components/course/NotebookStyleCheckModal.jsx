import React from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Dialog,
  DialogContent,
  DialogTitle,
  IconButton,
  LinearProgress,
  Paper,
  Typography,
} from '@mui/material';
import { Play, RefreshCw, ShieldCheck, Sparkles, Undo2, Wand2, X } from 'lucide-react';

function bandPalette(band) {
  if (band === 'low') return { color: '#34d399', bg: 'rgba(16, 185, 129, 0.16)', label: 'Low AI Signal' };
  if (band === 'high') return { color: '#f87171', bg: 'rgba(239, 68, 68, 0.16)', label: 'High AI Signal' };
  return { color: '#fbbf24', bg: 'rgba(245, 158, 11, 0.16)', label: 'Moderate AI Signal' };
}

export default function NotebookStyleCheckModal({
  open,
  loading,
  fixingKey,
  fixAllProgress = null,
  error,
  result,
  onClose,
  onRecheck,
  onJumpToCell,
  onQuickClean,
  onNaturalizeCell,
  onFixAll,
  canRevert = false,
  onRevert,
  onRunAndVerify,
}) {
  const score = result?.overall_ai_score ?? 0;
  const band = bandPalette(result?.risk_band);
  const findings = Array.isArray(result?.findings) ? result.findings : [];
  const hasAutoCleanable = findings.some((f) => f.auto_cleanable);

  return (
    <Dialog
      open={Boolean(open)}
      onClose={onClose}
      maxWidth="md"
      fullWidth
      aria-labelledby="notebook-style-check-title"
      slotProps={{
        paper: {
          sx: {
            bgcolor: '#202124',
            color: '#e8eaed',
            border: '1px solid #3c4043',
            borderRadius: '12px',
          },
        },
      }}
    >
      <DialogTitle id="notebook-style-check-title" sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', py: 1.25 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <ShieldCheck size={18} color="#8ab4f8" />
          <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
            AI Style &amp; Course Alignment Check
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          <Button
            size="small"
            variant="outlined"
            disabled={loading}
            startIcon={<RefreshCw size={13} />}
            onClick={onRecheck}
            sx={{ textTransform: 'none', color: '#e8eaed', borderColor: '#5f6368' }}
          >
            Re-check
          </Button>
          <IconButton size="small" onClick={onClose} aria-label="Close AI style check" sx={{ color: '#9aa0a6' }}>
            <X size={16} />
          </IconButton>
        </Box>
      </DialogTitle>

      <DialogContent dividers sx={{ borderColor: '#3c4043', p: 2, display: 'flex', flexDirection: 'column', gap: 2 }}>
        {loading && (
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', py: 6, gap: 1.5 }}>
            <CircularProgress size={22} />
            <Typography variant="body2">Analyzing code, prose, and course lecture alignment...</Typography>
          </Box>
        )}

        {!loading && error && <Alert severity="error">{error}</Alert>}

        {!loading && result && (
          <>
            <Paper elevation={0} sx={{ p: 2, bgcolor: '#282a2c', border: '1px solid #3c4043', borderRadius: 2 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1, mb: 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1.25 }}>
                  <Typography variant="h4" data-testid="ai-style-score" sx={{ fontWeight: 800, color: band.color }}>
                    {score}%
                  </Typography>
                  <Chip size="small" label={band.label} sx={{ bgcolor: band.bg, color: band.color, fontWeight: 700 }} />
                </Box>
                <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
                  <Chip size="small" label={`Code: ${result.breakdown?.code_score ?? 0}%`} sx={{ bgcolor: '#303134', color: '#e8eaed' }} />
                  <Chip size="small" label={`Prose: ${result.breakdown?.prose_score ?? 0}%`} sx={{ bgcolor: '#303134', color: '#e8eaed' }} />
                  <Chip
                    size="small"
                    label={
                      result.breakdown?.course_alignment_score != null
                        ? `Course Drift: ${result.breakdown.course_alignment_score}%`
                        : 'Course Fit: Static Only'
                    }
                    sx={{ bgcolor: '#303134', color: result.course_context_used ? '#8ab4f8' : '#9aa0a6' }}
                  />
                </Box>
              </Box>
              <LinearProgress
                variant="determinate"
                value={score}
                sx={{
                  height: 7,
                  borderRadius: 4,
                  mb: 1.25,
                  bgcolor: '#3c4043',
                  '& .MuiLinearProgress-bar': { bgcolor: band.color },
                }}
              />
              <Typography variant="body2" sx={{ color: '#e8eaed', mb: 0.5 }}>{result.summary}</Typography>
              <Typography variant="caption" sx={{ color: '#9aa0a6' }}>
                Estimated AI-signal score based on code/prose style heuristics and course lecture fit (not a formal plagiarism detector).
              </Typography>
            </Paper>

            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 1 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
                {onRunAndVerify && (
                  <Button
                    size="small"
                    variant="outlined"
                    disabled={Boolean(fixingKey)}
                    startIcon={<Play size={13} color="#81c995" />}
                    onClick={onRunAndVerify}
                    sx={{ textTransform: 'none', fontWeight: 700, color: '#81c995', borderColor: '#059669' }}
                  >
                    Run &amp; Verify All Cells
                  </Button>
                )}
                {canRevert && onRevert && (
                  <Button
                    size="small"
                    variant="outlined"
                    disabled={Boolean(fixingKey)}
                    startIcon={<Undo2 size={13} />}
                    onClick={onRevert}
                    sx={{ textTransform: 'none', fontWeight: 600, color: '#fbbf24', borderColor: '#5f6368' }}
                  >
                    Revert Last Clean
                  </Button>
                )}
              </Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                {hasAutoCleanable && (
                  <Button
                    size="small"
                    variant="outlined"
                    disabled={Boolean(fixingKey)}
                    startIcon={fixingKey === 'quick_clean' ? <CircularProgress size={13} color="inherit" /> : <Wand2 size={13} />}
                    onClick={onQuickClean}
                    sx={{ textTransform: 'none', fontWeight: 700, color: '#e8eaed', borderColor: '#5f6368' }}
                  >
                    Quick Clean Boilerplate
                  </Button>
                )}
                {findings.length > 0 && onFixAll && (
                  <Button
                    size="small"
                    variant="contained"
                    disabled={Boolean(fixingKey)}
                    startIcon={fixingKey === 'fix_all' ? <CircularProgress size={13} color="inherit" /> : <Sparkles size={13} />}
                    onClick={onFixAll}
                    sx={{ textTransform: 'none', fontWeight: 700 }}
                  >
                    {fixingKey === 'fix_all'
                      ? fixAllProgress?.total
                        ? `Fixing ${fixAllProgress.completed}/${fixAllProgress.total}…`
                        : 'Fixing All…'
                      : 'Fix All'}
                  </Button>
                )}
              </Box>
            </Box>

            {findings.length === 0 ? (
              <Alert severity="success">No notable AI style tells or out-of-syllabus patterns found.</Alert>
            ) : (
              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                {findings.map((f, i) => {
                  const isFixing = fixingKey === `cell-${f.cell_index}`;
                  return (
                    <Paper
                      key={`${f.cell_id}-${f.signal}-${i}`}
                      elevation={0}
                      sx={{ p: 1.25, bgcolor: '#282a2c', border: '1px solid #3c4043', borderRadius: 1.5, display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 1.5 }}
                    >
                      <Box sx={{ minWidth: 0 }}>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap', mb: 0.4 }}>
                          <Button
                            size="small"
                            onClick={() => onJumpToCell?.(f.cell_id)}
                            sx={{ textTransform: 'none', fontFamily: 'monospace', fontSize: '0.7rem', py: 0, px: 0.7, minWidth: 0, color: '#8ab4f8', bgcolor: 'rgba(138,180,248,0.12)' }}
                          >
                            #{f.cell_index} · {f.cell_id}
                          </Button>
                          <Chip size="small" label={f.category.replace('_', ' ')} sx={{ height: 19, fontSize: '0.67rem', bgcolor: '#303134', color: '#cbd5e1' }} />
                          <Chip size="small" label={f.severity} sx={{ height: 19, fontSize: '0.67rem', bgcolor: f.severity === 'high' ? 'rgba(239,68,68,0.2)' : 'rgba(245,158,11,0.16)', color: f.severity === 'high' ? '#fca5a5' : '#fcd34d' }} />
                        </Box>
                        <Typography variant="body2" sx={{ fontSize: '0.82rem', color: '#e8eaed' }}>{f.message}</Typography>
                      </Box>
                      <Button
                        size="small"
                        variant="outlined"
                        disabled={Boolean(fixingKey)}
                        startIcon={isFixing ? <CircularProgress size={12} color="inherit" /> : <Sparkles size={12} />}
                        onClick={() => onNaturalizeCell?.(f)}
                        sx={{ textTransform: 'none', fontSize: '0.72rem', whiteSpace: 'nowrap', borderColor: '#5f6368', color: '#e8eaed' }}
                      >
                        Naturalize
                      </Button>
                    </Paper>
                  );
                })}
              </Box>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
