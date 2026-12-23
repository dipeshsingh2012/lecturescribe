import React, { useState, useEffect, useId } from 'react';
import { Box, Typography, CircularProgress, Button, IconButton, Tooltip } from '@mui/material';
import {
  Brain,
  Check,
  CheckCircle2,
  AlertTriangle,
  Copy,
  XCircle,
  ChevronDown,
  ChevronUp,
  Square
} from 'lucide-react';

function formatStepDuration(ms) {
  const num = Number(ms);
  if (!Number.isFinite(num) || num <= 0) return '';
  if (num < 1000) return `${Math.round(num)}ms`;
  return `${(num / 1000).toFixed(1)}s`;
}

function formatStepsForClipboard(headerLabel, steps) {
  const statusGlyph = { done: '✓', warning: '⚠', warn: '⚠', error: '✕', running: '•' };
  const lines = [headerLabel];
  steps.forEach((step, idx) => {
    const glyph = statusGlyph[String(step.status || '').toLowerCase()] || '•';
    const label = step.label || step.title || `Step ${idx + 1}`;
    const dur = formatStepDuration(step.duration_ms);
    const detail = step.detail ? ` — ${step.detail}` : '';
    lines.push(`${glyph} ${label}${dur ? ` (${dur})` : ''}${detail}`);
  });
  return lines.join('\n');
}

function renderStatusIcon(status, accentColor) {
  const norm = String(status || '').toLowerCase();
  if (norm === 'done') {
    return <CheckCircle2 size={13} color="#22c55e" style={{ flexShrink: 0, marginTop: 2 }} />;
  }
  if (norm === 'warning' || norm === 'warn') {
    return <AlertTriangle size={13} color="#f59e0b" style={{ flexShrink: 0, marginTop: 2 }} />;
  }
  if (norm === 'error') {
    return <XCircle size={13} color="#ef4444" style={{ flexShrink: 0, marginTop: 2 }} />;
  }
  return <CircularProgress size={12} thickness={5} sx={{ color: accentColor, flexShrink: 0, mt: '3px' }} />;
}

export default function ThinkingStepsTrace({
  steps = [],
  isStreaming = false,
  defaultExpanded = false,
  totalDurationMs = null,
  variant = 'light',
  palette = null,
  onCancel = null,
  testId = 'copilot-thinking-steps'
}) {
  const [expanded, setExpanded] = useState(Boolean(isStreaming || defaultExpanded));
  const [copied, setCopied] = useState(false);
  const panelId = useId();

  useEffect(() => {
    if (isStreaming) {
      setExpanded(true);
    }
  }, [isStreaming]);

  const safeSteps = Array.isArray(steps) ? steps.filter(Boolean) : [];
  if (safeSteps.length === 0) return null;

  const isDark = variant === 'dark';
  const colors = {
    bg: isDark ? '#18191b' : (palette?.cardBg || 'rgba(15, 23, 42, 0.03)'),
    border: isDark ? '#3c4043' : (palette?.cardBorder || 'rgba(15, 23, 42, 0.12)'),
    textPrimary: isDark ? '#e8eaed' : (palette?.textPrimary || '#0f172a'),
    textSecondary: isDark ? '#9aa0a6' : (palette?.textSecondary || '#475569'),
    accent: isDark ? '#8ab4f8' : (palette?.primary || '#4f46e5'),
    hoverBg: isDark ? 'rgba(138, 180, 248, 0.08)' : 'rgba(79, 70, 229, 0.05)',
    rail: isDark ? 'rgba(138, 180, 248, 0.25)' : 'rgba(79, 70, 229, 0.2)'
  };

  const activeRunning = [...safeSteps].reverse().find((s) => String(s.status || '').toLowerCase() === 'running');
  const summedMs = safeSteps.reduce((acc, s) => acc + (Number(s.duration_ms) || 0), 0);
  const resolvedMs = Number(totalDurationMs) > 0 ? Number(totalDurationMs) : summedMs;
  const durationLabel = formatStepDuration(resolvedMs);
  const stepCountText = `${safeSteps.length} step${safeSteps.length === 1 ? '' : 's'}`;

  const headerLabel = isStreaming
    ? `Thinking · ${activeRunning?.label || activeRunning?.title || 'Working…'}`
    : `Thought${durationLabel ? ` for ${durationLabel}` : ''} · ${stepCountText}`;

  const handleCopySteps = async (e) => {
    e.stopPropagation();
    try {
      await navigator.clipboard?.writeText?.(formatStepsForClipboard(headerLabel, safeSteps));
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // Ignore clipboard permission denials in restricted environments
    }
  };

  return (
    <Box
      data-testid={testId}
      sx={{
        mb: isStreaming ? 0 : 1.25,
        borderRadius: '10px',
        bgcolor: colors.bg,
        border: `1px solid ${colors.border}`,
        overflow: 'hidden'
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', pr: 0.6 }}>
        <Box
          component="button"
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          aria-expanded={expanded}
          aria-controls={panelId}
          aria-label={expanded ? 'Collapse thinking steps' : 'Expand thinking steps'}
          sx={{
            flex: 1,
            minWidth: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 1,
            px: 1.25,
            py: 0.75,
            border: 'none',
            bgcolor: 'transparent',
            color: colors.textPrimary,
            cursor: 'pointer',
            textAlign: 'left',
            '&:hover': { bgcolor: colors.hoverBg }
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.9, minWidth: 0 }}>
            {isStreaming ? (
              <CircularProgress size={13} thickness={5} sx={{ color: colors.accent, flexShrink: 0 }} />
            ) : (
              <Brain size={14} color={colors.accent} style={{ flexShrink: 0 }} />
            )}
            <Typography
              variant="caption"
              sx={{
                fontWeight: 600,
                fontSize: '0.75rem',
                color: isStreaming ? colors.textPrimary : colors.textSecondary,
                whiteSpace: 'nowrap',
                overflow: 'hidden',
                textOverflow: 'ellipsis'
              }}
            >
              {headerLabel}
            </Typography>
          </Box>
          <Box sx={{ color: colors.textSecondary, display: 'flex', alignItems: 'center', flexShrink: 0 }}>
            {expanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </Box>
        </Box>
        <Tooltip title={copied ? 'Copied thinking steps' : 'Copy thinking steps'}>
          <IconButton
            size="small"
            onClick={handleCopySteps}
            aria-label={copied ? 'Copied thinking steps' : 'Copy thinking steps'}
            sx={{ p: 0.45, color: copied ? '#22c55e' : colors.textSecondary, '&:hover': { bgcolor: colors.hoverBg, color: colors.textPrimary } }}
          >
            {copied ? <Check size={13} /> : <Copy size={13} />}
          </IconButton>
        </Tooltip>
        {isStreaming && typeof onCancel === 'function' && (
          <Button
            size="small"
            onClick={onCancel}
            startIcon={<Square size={10} />}
            aria-label="Stop generating"
            sx={{
              textTransform: 'none',
              fontSize: '0.7rem',
              fontWeight: 700,
              minWidth: 0,
              px: 0.85,
              py: 0.2,
              color: isDark ? '#fca5a5' : '#dc2626',
              '&:hover': { bgcolor: 'rgba(239, 68, 68, 0.12)' }
            }}
          >
            Stop
          </Button>
        )}
      </Box>

      {expanded && (
        <Box
          id={panelId}
          sx={{
            px: 1.5,
            pb: 1.1,
            pt: 0.25,
            ml: 1.2,
            borderLeft: `2px solid ${colors.rail}`,
            display: 'flex',
            flexDirection: 'column',
            gap: 0.75
          }}
        >
          {safeSteps.map((step, idx) => {
            const label = step.label || step.title || `Step ${idx + 1}`;
            const stepDur = formatStepDuration(step.duration_ms);
            return (
              <Box key={step.id || idx} sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 0.8, minWidth: 0 }}>
                  {renderStatusIcon(step.status, colors.accent)}
                  <Box sx={{ minWidth: 0 }}>
                    <Typography
                      variant="caption"
                      sx={{ fontWeight: 600, fontSize: '0.73rem', color: colors.textPrimary, display: 'block', lineHeight: 1.35 }}
                    >
                      {label}
                    </Typography>
                    {step.detail && (
                      <Typography
                        variant="caption"
                        sx={{ fontSize: '0.69rem', color: colors.textSecondary, display: 'block', lineHeight: 1.3 }}
                      >
                        {step.detail}
                      </Typography>
                    )}
                  </Box>
                </Box>
                {stepDur && (
                  <Typography
                    variant="caption"
                    sx={{ fontSize: '0.66rem', color: colors.textSecondary, fontFamily: 'monospace', flexShrink: 0, mt: '1px' }}
                  >
                    {stepDur}
                  </Typography>
                )}
              </Box>
            );
          })}
        </Box>
      )}
    </Box>
  );
}
