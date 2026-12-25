import React, { useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography,
} from '@mui/material';
import { Check, Copy, History, RefreshCw, Scale, Sparkles, Square, X } from 'lucide-react';
import ThinkingStepsTrace from '../common/ThinkingStepsTrace';
import SecondOpinionReportView from './SecondOpinionReportView';
import { formatSecondOpinionReportMarkdown } from '../../hooks/useNotebookSecondOpinion';

const REVIEWER_OPTIONS = [
  { value: 'auto', label: 'Auto (Different Model Family)' },
  { value: 'openai/gpt-oss-120b', label: 'Groq GPT-OSS 120B' },
  { value: 'qwen/qwen3.8-27b', label: 'Groq Qwen 3.8 27B' },
  { value: 'gemini-3-flash-preview', label: 'Gemini 3 Flash Preview' },
  { value: 'gemini-4-hydrogen', label: 'Gemini 4 Hydrogen' },
];

export default function NotebookSecondOpinionModal({
  open,
  loading,
  steps = [],
  history = [],
  selectedVersion = null,
  onSelectVersion,
  report,
  error,
  authorModel = '',
  onClose,
  onRunAudit,
  onStopAudit,
  onJumpToCell,
  onFixIssues,
}) {
  const [freshKernelRerun, setFreshKernelRerun] = useState(false);
  const [reviewerModel, setReviewerModel] = useState('auto');
  const [focusNotes, setFocusNotes] = useState('');
  const [copiedAudit, setCopiedAudit] = useState(false);

  const handleCopyAudit = async () => {
    const md = formatSecondOpinionReportMarkdown(report);
    if (!md) return;
    try {
      await navigator.clipboard.writeText(md);
      setCopiedAudit(true);
      setTimeout(() => setCopiedAudit(false), 1800);
    } catch {}
  };

  const handleRun = () => {
    onRunAudit?.({
      freshKernelRerun,
      reviewerModel: reviewerModel === 'auto' ? null : reviewerModel,
      focusNotes,
    });
  };

  const actionableIssues = (report?.issues || []).filter(
    (i) => i.severity === 'critical' || i.severity === 'warning'
  );
  const activeIdx = history.findIndex((h) => h.version === (report?.version ?? selectedVersion));
  const prevReport = activeIdx > 0 ? history[activeIdx - 1] : null;
  const scoreDelta =
    prevReport && typeof report?.overall_score === 'number' && typeof prevReport?.overall_score === 'number'
      ? report.overall_score - prevReport.overall_score
      : null;

  return (
    <Dialog
      open={Boolean(open)}
      onClose={onClose}
      maxWidth="md"
      fullWidth
      aria-labelledby="notebook-second-opinion-title"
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
      <DialogTitle
        id="notebook-second-opinion-title"
        sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', py: 1.25 }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Scale size={18} color="#8ab4f8" />
          <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
            Second Opinion — Independent Assignment Audit
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          {report && (
            <Button
              size="small"
              variant="outlined"
              startIcon={copiedAudit ? <Check size={13} /> : <Copy size={13} />}
              onClick={handleCopyAudit}
              aria-label="Copy audit report"
              sx={{
                textTransform: 'none',
                fontSize: '0.75rem',
                color: copiedAudit ? '#34d399' : '#e8eaed',
                borderColor: copiedAudit ? '#34d399' : '#5f6368',
              }}
            >
              {copiedAudit ? 'Copied' : 'Copy Audit'}
            </Button>
          )}
          <IconButton size="small" onClick={onClose} aria-label="Close Second Opinion" sx={{ color: '#9aa0a6' }}>
            <X size={16} />
          </IconButton>
        </Box>
      </DialogTitle>

      <DialogContent dividers sx={{ borderColor: '#3c4043', p: 2, display: 'flex', flexDirection: 'column', gap: 2 }}>
        <Box
          sx={{
            p: 1.5,
            bgcolor: '#282a2c',
            border: '1px solid #3c4043',
            borderRadius: 2,
            display: 'flex',
            flexDirection: 'column',
            gap: 1.5,
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1.5 }}>
            <FormControlLabel
              control={
                <Switch
                  size="small"
                  checked={freshKernelRerun}
                  onChange={(e) => setFreshKernelRerun(e.target.checked)}
                  slotProps={{ input: { 'aria-label': 'Fresh Kernel Re-Run' } }}
                />
              }
              label={
                <Typography variant="caption" sx={{ color: '#e8eaed', fontWeight: 600 }}>
                  Fresh Kernel Re-Run (Restart &amp; Run All like clean Google Colab)
                </Typography>
              }
            />
            <FormControl size="small" sx={{ minWidth: 230 }}>
              <InputLabel id="second-opinion-reviewer-label" sx={{ color: '#9aa0a6' }}>
                Reviewer Model
              </InputLabel>
              <Select
                labelId="second-opinion-reviewer-label"
                label="Reviewer Model"
                value={reviewerModel}
                onChange={(e) => setReviewerModel(e.target.value)}
                sx={{ color: '#e8eaed', fontSize: '0.8rem', '& .MuiOutlinedInput-notchedOutline': { borderColor: '#5f6368' } }}
              >
                {REVIEWER_OPTIONS.map((opt) => (
                  <MenuItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Box>

          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <TextField
              size="small"
              fullWidth
              label="Optional Focus Notes"
              placeholder="e.g., Double-check Shapiro-Wilk per group, all 3 Excel tabs, and alpha=0.0001"
              value={focusNotes}
              onChange={(e) => setFocusNotes(e.target.value)}
              slotProps={{
                input: { sx: { color: '#e8eaed', fontSize: '0.82rem' } },
              }}
              sx={{
                '& .MuiInputLabel-root': { color: '#9aa0a6' },
                '& .MuiOutlinedInput-notchedOutline': { borderColor: '#5f6368' },
              }}
            />
            {loading ? (
              <Button
                variant="outlined"
                color="error"
                size="small"
                startIcon={<Square size={13} />}
                onClick={onStopAudit}
                sx={{ textTransform: 'none', minWidth: 110, height: 38 }}
              >
                Stop
              </Button>
            ) : (
              <Button
                variant="contained"
                size="small"
                startIcon={<RefreshCw size={13} />}
                onClick={handleRun}
                sx={{ textTransform: 'none', fontWeight: 700, minWidth: 120, height: 38, bgcolor: '#1a73e8' }}
              >
                {report ? 'Re-Audit' : 'Run Audit'}
              </Button>
            )}
          </Box>
          {authorModel && (
            <Typography variant="caption" sx={{ color: '#9aa0a6' }}>
              Authoring model: <strong>{authorModel}</strong> — Auto mode picks an independent model family with zero authoring chat bias.
            </Typography>
          )}
        </Box>

        {steps.length > 0 && <ThinkingStepsTrace steps={steps} isStreaming={loading} dark />}
        {error && <Alert severity="error">{error}</Alert>}
        {history.length > 0 && (
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <History size={15} color="#9aa0a6" />
              <FormControl size="small" sx={{ minWidth: 260 }}>
                <InputLabel id="second-opinion-version-label" sx={{ color: '#9aa0a6' }}>
                  Audit Version
                </InputLabel>
                <Select
                  labelId="second-opinion-version-label"
                  label="Audit Version"
                  value={report?.version ?? selectedVersion ?? history[history.length - 1].version}
                  onChange={(e) => onSelectVersion?.(Number(e.target.value))}
                  sx={{ color: '#e8eaed', fontSize: '0.78rem', '& .MuiOutlinedInput-notchedOutline': { borderColor: '#5f6368' } }}
                >
                  {[...history].reverse().map((item, idx) => (
                    <MenuItem key={item.audit_id || `v-${item.version}`} value={item.version}>
                      {`v${item.version}${idx === 0 ? ' (Latest)' : ''} — ${item.overall_score ?? 0}/100 · ${item.reviewer_model || 'Reviewer'}`}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Box>
            {scoreDelta !== null && prevReport && (
              <Chip
                size="small"
                data-testid="second-opinion-score-delta"
                label={`${scoreDelta > 0 ? '+' : ''}${scoreDelta} vs v${prevReport.version}`}
                sx={{
                  fontWeight: 700,
                  bgcolor: scoreDelta > 0 ? 'rgba(16, 185, 129, 0.16)' : scoreDelta < 0 ? 'rgba(239, 68, 68, 0.16)' : '#303134',
                  color: scoreDelta > 0 ? '#34d399' : scoreDelta < 0 ? '#f87171' : '#bdc1c6',
                }}
              />
            )}
          </Box>
        )}
        {report && (
          <SecondOpinionReportView
            report={report}
            onJumpToCell={onJumpToCell}
            onFixIssues={onFixIssues}
          />
        )}
      </DialogContent>

      {report && actionableIssues.length > 0 && (
        <DialogActions sx={{ px: 2, py: 1.25, borderTop: '1px solid #3c4043' }}>
          <Button
            variant="contained"
            size="small"
            startIcon={<Sparkles size={14} />}
            onClick={() => onFixIssues?.(actionableIssues)}
            sx={{ textTransform: 'none', fontWeight: 700, bgcolor: '#1a73e8' }}
          >
            Send {actionableIssues.length} Issue(s) to Co-Pilot to Fix
          </Button>
        </DialogActions>
      )}
    </Dialog>
  );
}
