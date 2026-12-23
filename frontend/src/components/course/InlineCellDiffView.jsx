import React, { useMemo } from 'react';
import { Box, Button, Typography } from '@mui/material';
import { Check, Play, X } from 'lucide-react';
import { computeLineDiff, summarizeDiffStats } from '../../utils/lineDiff';

export default function InlineCellDiffView({
  oldText = '',
  newText = '',
  onAccept = null,
  onAcceptAndRun = null,
  onReject = null,
  disabled = false,
  testId = 'inline-cell-diff'
}) {
  const diffLines = useMemo(() => computeLineDiff(oldText, newText), [oldText, newText]);
  const stats = useMemo(() => summarizeDiffStats(diffLines), [diffLines]);

  return (
    <Box
      data-testid={testId}
      sx={{
        borderRadius: 1.5,
        overflow: 'hidden',
        border: '1px solid #3c4043',
        bgcolor: '#131314'
      }}
    >
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          px: 1,
          py: 0.4,
          bgcolor: '#1e1f22',
          borderBottom: '1px solid #3c4043'
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Typography variant="caption" sx={{ fontSize: '0.67rem', fontWeight: 700, color: '#9aa0a6' }}>
            Inline Diff
          </Typography>
          <Typography variant="caption" sx={{ fontSize: '0.67rem', fontWeight: 700, color: '#4ade80', fontFamily: 'monospace' }}>
            +{stats.added}
          </Typography>
          <Typography variant="caption" sx={{ fontSize: '0.67rem', fontWeight: 700, color: '#f87171', fontFamily: 'monospace' }}>
            -{stats.removed}
          </Typography>
        </Box>
        {(onAccept || onReject) && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            {onAccept && (
              <Button
                size="small"
                disabled={disabled}
                startIcon={<Check size={11} />}
                onClick={onAccept}
                aria-label="Accept cell diff"
                sx={{ textTransform: 'none', fontSize: '0.68rem', fontWeight: 700, py: 0.1, px: 0.75, minWidth: 0, color: '#4ade80' }}
              >
                Accept
              </Button>
            )}
            {onAcceptAndRun && (
              <Button
                size="small"
                disabled={disabled}
                startIcon={<Play size={10} />}
                onClick={onAcceptAndRun}
                aria-label="Accept and run cell diff"
                sx={{ textTransform: 'none', fontSize: '0.68rem', fontWeight: 700, py: 0.1, px: 0.75, minWidth: 0, color: '#8ab4f8' }}
              >
                Accept &amp; Run
              </Button>
            )}
            {onReject && (
              <Button
                size="small"
                disabled={disabled}
                startIcon={<X size={11} />}
                onClick={onReject}
                aria-label="Reject cell diff"
                sx={{ textTransform: 'none', fontSize: '0.68rem', fontWeight: 700, py: 0.1, px: 0.65, minWidth: 0, color: '#f87171' }}
              >
                Reject
              </Button>
            )}
          </Box>
        )}
      </Box>
      <Box
        component="pre"
        sx={{
          m: 0,
          py: 0.6,
          maxHeight: 260,
          overflow: 'auto',
          fontFamily: 'Consolas, Monaco, "Courier New", monospace',
          fontSize: '0.73rem',
          lineHeight: 1.45
        }}
      >
        {diffLines.map((row, idx) => {
          const isAdd = row.type === 'add';
          const isRem = row.type === 'remove';
          return (
            <Box
              key={idx}
              component="div"
              sx={{
                px: 1,
                whiteSpace: 'pre',
                bgcolor: isAdd ? 'rgba(34, 197, 94, 0.16)' : isRem ? 'rgba(239, 68, 68, 0.16)' : 'transparent',
                color: isAdd ? '#bbf7d0' : isRem ? '#fecaca' : '#cbd5e1'
              }}
            >
              <span style={{ display: 'inline-block', width: 14, opacity: 0.85, userSelect: 'none' }}>
                {isAdd ? '+' : isRem ? '-' : ' '}
              </span>
              {row.text}
            </Box>
          );
        })}
      </Box>
    </Box>
  );
}
