import React, { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  Typography,
} from '@mui/material';
import { AlertTriangle, Check, Copy, Eye, EyeOff, RefreshCw, Scale, Sparkles, X } from 'lucide-react';
import ThinkingStepsTrace from '../common/ThinkingStepsTrace';
import SecondOpinionControlsBar from './SecondOpinionControlsBar';
import SecondOpinionReportView from './SecondOpinionReportView';
import { formatSecondOpinionReportMarkdown } from '../../hooks/useNotebookSecondOpinion';
import { evaluateAuditFreshness } from '../../utils/secondOpinionFreshness';

export default function NotebookSecondOpinionModal({
  open,
  loading,
  steps = [],
  history = [],
  selectedVersion = null,
  onSelectVersion,
  report,
  currentCells = [],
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
  const [settingsOpen, setSettingsOpen] = useState(!report);
  const [showStaleReport, setShowStaleReport] = useState(false);
  const [selectedIssueIds, setSelectedIssueIds] = useState(() => new Set());

  const freshness = useMemo(() => evaluateAuditFreshness(report, currentCells), [report, currentCells]);

  useEffect(() => {
    setSettingsOpen(!report);
    setShowStaleReport(false);
    const defaultSelected = new Set(
      (report?.issues || [])
        .filter((i) => i.severity === 'critical' || i.severity === 'warning')
        .map((i) => i.id)
    );
    setSelectedIssueIds(defaultSelected);
  }, [report?.audit_id, report?.version, Boolean(report)]);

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
    setShowStaleReport(false);
    onRunAudit?.({
      freshKernelRerun,
      reviewerModel: reviewerModel === 'auto' ? null : reviewerModel,
      focusNotes,
    });
  };

  const handleToggleIssue = (issueId) => {
    setSelectedIssueIds((prev) => {
      const next = new Set(prev);
      if (next.has(issueId)) next.delete(issueId);
      else next.add(issueId);
      return next;
    });
  };

  const selectedIssues = (report?.issues || []).filter((i) => selectedIssueIds.has(i.id));
  const activeIdx = history.findIndex((h) => h.version === (report?.version ?? selectedVersion));
  const prevReport = activeIdx > 0 ? history[activeIdx - 1] : null;
  const scoreDelta =
    prevReport && typeof report?.overall_score === 'number' && typeof prevReport?.overall_score === 'number'
      ? report.overall_score - prevReport.overall_score
      : null;

  const shouldRenderReport = Boolean(report) && !loading && (!freshness.isStale || showStaleReport);

  return (
    <Dialog
      open={Boolean(open)}
      onClose={onClose}
      maxWidth="md"
      fullWidth
      aria-labelledby="notebook-second-opinion-title"
      slotProps={{
        paper: {
          sx: { bgcolor: '#202124', color: '#e8eaed', border: '1px solid #3c4043', borderRadius: '12px' },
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
          {report && !loading && (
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
          <IconButton size="small" onClick={onClose} aria-label="Close Second Opinion" sx={{ color: '#cbd5e1', '&:hover': { color: '#ffffff', bgcolor: 'rgba(255,255,255,0.08)' } }}>
            <X size={16} />
          </IconButton>
        </Box>
      </DialogTitle>

      <DialogContent dividers sx={{ borderColor: '#3c4043', p: 2, display: 'flex', flexDirection: 'column', gap: 1.75 }}>
        <SecondOpinionControlsBar
          loading={loading}
          hasReport={Boolean(report)}
          settingsOpen={settingsOpen}
          onToggleSettings={() => setSettingsOpen((v) => !v)}
          freshKernelRerun={freshKernelRerun}
          onFreshKernelChange={setFreshKernelRerun}
          reviewerModel={reviewerModel}
          onReviewerModelChange={setReviewerModel}
          focusNotes={focusNotes}
          onFocusNotesChange={setFocusNotes}
          authorModel={authorModel}
          history={history}
          selectedVersion={selectedVersion}
          reportVersion={report?.version}
          onSelectVersion={onSelectVersion}
          scoreDelta={scoreDelta}
          prevVersion={prevReport ? prevReport.version : null}
          onRun={handleRun}
          onStop={onStopAudit}
        />

        {steps.length > 0 && <ThinkingStepsTrace steps={steps} isStreaming={loading} dark />}
        {error && (
          <Alert
            severity="error"
            sx={{
              bgcolor: 'rgba(239, 68, 68, 0.16)',
              color: '#fecaca',
              border: '1px solid rgba(248, 113, 113, 0.45)',
              '& .MuiAlert-icon': { color: '#fca5a5' },
            }}
          >
            {error}
          </Alert>
        )}

        {report && !loading && freshness.isStale && (
          <Box
            data-testid="second-opinion-stale-banner"
            sx={{
              p: 1.5,
              borderRadius: 2,
              bgcolor: '#2b2416',
              border: '1px solid rgba(251, 191, 36, 0.55)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: 1.25,
            }}
          >
            <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, flex: 1, minWidth: 220 }}>
              <AlertTriangle size={17} color="#fcd34d" style={{ marginTop: 2, flexShrink: 0 }} />
              <Box>
                <Typography variant="body2" sx={{ fontWeight: 700, color: '#fef3c7' }}>
                  Outdated Audit{report.version ? ` (v${report.version})` : ''}
                </Typography>
                <Typography variant="caption" sx={{ color: '#fde68a', display: 'block' }}>
                  {freshness.reason} Run a fresh audit for up-to-date findings.
                </Typography>
              </Box>
            </Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
              <Button
                size="small"
                variant="contained"
                startIcon={<RefreshCw size={13} />}
                onClick={handleRun}
                sx={{ textTransform: 'none', fontWeight: 700, bgcolor: '#d97706', color: '#ffffff', '&:hover': { bgcolor: '#b45309' } }}
              >
                Run Fresh Audit
              </Button>
              <Button
                size="small"
                variant="outlined"
                startIcon={showStaleReport ? <EyeOff size={13} /> : <Eye size={13} />}
                onClick={() => setShowStaleReport((v) => !v)}
                sx={{
                  textTransform: 'none',
                  fontWeight: 600,
                  color: '#fef3c7',
                  borderColor: 'rgba(251, 191, 36, 0.65)',
                  '&:hover': { bgcolor: 'rgba(251, 191, 36, 0.12)', borderColor: '#fcd34d' },
                }}
              >
                {showStaleReport ? 'Hide Outdated Audit' : 'View Outdated Audit'}
              </Button>
            </Box>
          </Box>
        )}

        {shouldRenderReport && (
          <Box
            sx={
              freshness.isStale
                ? { p: 1.25, borderRadius: 2, border: '1px dashed rgba(251, 191, 36, 0.45)', bgcolor: 'rgba(251, 191, 36, 0.04)' }
                : undefined
            }
          >
            <SecondOpinionReportView
              report={report}
              liveCellIdSet={freshness.liveCellIdSet}
              selectedIssueIds={selectedIssueIds}
              onToggleIssue={handleToggleIssue}
              onJumpToCell={onJumpToCell}
              onFixIssues={onFixIssues}
            />
          </Box>
        )}
      </DialogContent>

      {shouldRenderReport && selectedIssues.length > 0 && (
        <DialogActions sx={{ px: 2, py: 1.25, borderTop: '1px solid #3c4043', justifyContent: 'space-between' }}>
          <Box>
            {freshness.isStale && (
              <Chip
                size="small"
                label="Outdated audit — re-audit recommended"
                sx={{ bgcolor: '#2b2416', color: '#fde68a', border: '1px solid rgba(251, 191, 36, 0.5)', fontWeight: 600, fontSize: '0.74rem' }}
              />
            )}
          </Box>
          <Button
            variant="contained"
            size="small"
            startIcon={<Sparkles size={14} />}
            onClick={() => onFixIssues?.(selectedIssues)}
            sx={{ textTransform: 'none', fontWeight: 700, color: '#ffffff', bgcolor: '#1a73e8', '&:hover': { bgcolor: '#1b66c9' } }}
          >
            Send {selectedIssues.length} Issue(s) to Co-Pilot to Fix
          </Button>
        </DialogActions>
      )}
    </Dialog>
  );
}
