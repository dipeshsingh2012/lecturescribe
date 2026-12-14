import React, { useEffect, useState } from 'react';
import { Box, Button, Chip, CircularProgress, IconButton, LinearProgress, Paper, Typography } from '@mui/material';
import { CheckCircle2, AlertTriangle, Square, X } from 'lucide-react';

function formatElapsed(ms) {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  if (totalSec < 60) return `${totalSec}s`;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${mins}m ${secs}s`;
}

export default function RunAllProgressBanner({
  runAllState,
  onStop,
  onDismissSummary,
  colabDark = false,
}) {
  const [nowMs, setNowMs] = useState(() => Date.now());
  const isActive = Boolean(runAllState?.active);
  const summary = runAllState?.summary || null;

  useEffect(() => {
    if (!isActive || !runAllState?.startedAt) return undefined;
    setNowMs(Date.now());
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, [isActive, runAllState?.startedAt]);

  if (!isActive && !summary) return null;

  const totalSteps = runAllState?.totalSteps || 0;
  const completedCount = runAllState?.completedCount || 0;
  const currentStep = runAllState?.currentStep || 0;
  const progressPct = totalSteps > 0 ? Math.min(100, Math.round((completedCount / totalSteps) * 100)) : 0;
  const elapsedMs = isActive
    ? Math.max(0, nowMs - (runAllState?.startedAt || nowMs))
    : (summary?.elapsedMs || 0);

  const bg = colabDark ? '#202124' : '#ffffff';
  const borderColor = isActive
    ? (colabDark ? '#8ab4f8' : '#3b82f6')
    : summary?.status === 'ok'
      ? (colabDark ? '#34d399' : '#10b981')
      : (colabDark ? '#f28b82' : '#ef4444');

  return (
    <Paper
      elevation={0}
      data-testid="run-all-progress-banner"
      sx={{
        position: 'sticky',
        top: 0,
        zIndex: 20,
        px: 1.5,
        py: 1,
        borderRadius: 2,
        border: `1px solid ${borderColor}`,
        bgcolor: bg,
        boxShadow: colabDark ? '0 4px 14px rgba(0,0,0,0.45)' : '0 4px 12px rgba(15,23,42,0.08)',
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0, flexWrap: 'wrap' }}>
          {isActive ? (
            <CircularProgress size={15} sx={{ color: colabDark ? '#8ab4f8' : '#2563eb', flexShrink: 0 }} />
          ) : summary?.status === 'ok' ? (
            <CheckCircle2 size={16} color={colabDark ? '#81c995' : '#059669'} />
          ) : (
            <AlertTriangle size={16} color={colabDark ? '#f28b82' : '#dc2626'} />
          )}

          <Typography
            variant="caption"
            sx={{
              fontWeight: 700,
              fontSize: '0.78rem',
              color: colabDark ? '#e8eaed' : '#0f172a',
            }}
          >
            {isActive
              ? `Running all cells • Cell ${currentStep} of ${totalSteps}`
              : summary?.message}
          </Typography>

          <Chip
            size="small"
            label={`${completedCount}/${totalSteps} done • ${formatElapsed(elapsedMs)}`}
            sx={{
              height: 20,
              fontSize: '0.68rem',
              fontWeight: 600,
              bgcolor: colabDark ? '#282a2c' : '#f1f5f9',
              color: colabDark ? '#bdc1c6' : '#475569',
            }}
          />
        </Box>

        {isActive ? (
          <Button
            size="small"
            variant="outlined"
            color="error"
            startIcon={<Square size={12} />}
            onClick={onStop}
            aria-label="Stop Run All"
            sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.72rem', py: 0.2, px: 1 }}
          >
            Stop
          </Button>
        ) : (
          <IconButton
            size="small"
            onClick={onDismissSummary}
            aria-label="Dismiss Run All summary"
            sx={{ p: 0.3, color: colabDark ? '#9aa0a6' : '#64748b' }}
          >
            <X size={14} />
          </IconButton>
        )}
      </Box>

      {isActive && (
        <LinearProgress
          variant={completedCount > 0 ? 'determinate' : 'indeterminate'}
          value={progressPct}
          sx={{
            mt: 0.85,
            height: 4,
            borderRadius: 99,
            bgcolor: colabDark ? '#3c4043' : '#e2e8f0',
            '& .MuiLinearProgress-bar': {
              bgcolor: colabDark ? '#8ab4f8' : '#2563eb',
            },
          }}
        />
      )}
    </Paper>
  );
}
