import React, { useState } from 'react';
import { Box, Button, Chip, Collapse, Paper, Typography } from '@mui/material';
import { CheckCheck, Eye, EyeOff, GitCompare, RotateCcw, Trash2 } from 'lucide-react';
import InlineCellDiffView from './InlineCellDiffView';

export default function NotebookChangesBar({
  pendingDiff,
  showDiffs = true,
  onToggleShowDiffs,
  onKeepAll,
  onRevertAll,
  onRestoreRemovedCell,
}) {
  const [removedExpanded, setRemovedExpanded] = useState(false);
  const summary = pendingDiff?.summary;
  if (!summary?.hasChanges) return null;

  const removedCells = Array.isArray(pendingDiff?.removedCells) ? pendingDiff.removedCells : [];

  return (
    <Paper
      elevation={0}
      data-testid="notebook-changes-bar"
      sx={{
        mb: 1.5,
        p: 1.25,
        bgcolor: '#1e2024',
        border: '1px solid #3c4043',
        borderLeft: '3px solid #8ab4f8',
        borderRadius: '10px',
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          <GitCompare size={16} color="#8ab4f8" />
          <Typography variant="caption" sx={{ fontWeight: 700, color: '#e8eaed', fontSize: '0.78rem' }}>
            Co-Pilot Changes
          </Typography>
          {summary.modifiedCount > 0 && (
            <Chip
              size="small"
              label={`${summary.modifiedCount} modified`}
              sx={{ height: 20, fontSize: '0.7rem', bgcolor: 'rgba(245, 158, 11, 0.16)', color: '#fbbf24', fontWeight: 700 }}
            />
          )}
          {summary.addedCount > 0 && (
            <Chip
              size="small"
              label={`${summary.addedCount} added`}
              sx={{ height: 20, fontSize: '0.7rem', bgcolor: 'rgba(34, 197, 94, 0.16)', color: '#4ade80', fontWeight: 700 }}
            />
          )}
          {summary.removedCount > 0 && (
            <Chip
              size="small"
              icon={<Trash2 size={11} color="#f87171" />}
              label={`${summary.removedCount} removed`}
              onClick={() => setRemovedExpanded((v) => !v)}
              sx={{ height: 20, fontSize: '0.7rem', bgcolor: 'rgba(239, 68, 68, 0.16)', color: '#f87171', fontWeight: 700, cursor: 'pointer' }}
            />
          )}
          <Typography variant="caption" sx={{ fontFamily: 'monospace', fontWeight: 700, color: '#4ade80' }}>
            +{summary.totalAddedLines}
          </Typography>
          <Typography variant="caption" sx={{ fontFamily: 'monospace', fontWeight: 700, color: '#f87171' }}>
            -{summary.totalRemovedLines}
          </Typography>
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
          <Button
            size="small"
            variant="text"
            startIcon={showDiffs ? <EyeOff size={13} /> : <Eye size={13} />}
            onClick={onToggleShowDiffs}
            sx={{ textTransform: 'none', fontSize: '0.73rem', color: '#e8eaed', '&:hover': { bgcolor: '#2d2f31' } }}
          >
            {showDiffs ? 'Hide Diffs' : 'Show Diffs'}
          </Button>
          <Button
            size="small"
            variant="outlined"
            startIcon={<RotateCcw size={13} />}
            onClick={onRevertAll}
            sx={{
              textTransform: 'none',
              fontSize: '0.73rem',
              color: '#fca5a5',
              borderColor: 'rgba(248, 113, 113, 0.6)',
              '&:hover': { bgcolor: 'rgba(239, 68, 68, 0.14)', borderColor: '#f87171' }
            }}
          >
            Revert All
          </Button>
          <Button
            size="small"
            variant="contained"
            startIcon={<CheckCheck size={13} />}
            onClick={onKeepAll}
            sx={{
              textTransform: 'none',
              fontSize: '0.73rem',
              fontWeight: 700,
              color: '#ffffff',
              bgcolor: '#1e8e3e',
              '&:hover': { bgcolor: '#188038' }
            }}
          >
            Keep All
          </Button>
        </Box>
      </Box>

      {removedCells.length > 0 && (
        <Collapse in={removedExpanded}>
          <Box sx={{ mt: 1.25, display: 'flex', flexDirection: 'column', gap: 1 }}>
            {removedCells.map((rem) => (
              <Box key={rem.cellId} sx={{ border: '1px solid rgba(239, 68, 68, 0.35)', borderRadius: 1.5, p: 1, bgcolor: '#18191c' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 0.75 }}>
                  <Typography variant="caption" sx={{ color: '#fca5a5', fontWeight: 700, fontFamily: 'monospace' }}>
                    Removed {rem.cell?.cell_type || 'cell'} · {rem.cellId} (was #{rem.originalIndex + 1})
                  </Typography>
                  <Button
                    size="small"
                    variant="outlined"
                    startIcon={<RotateCcw size={11} />}
                    onClick={() => onRestoreRemovedCell?.(rem)}
                    sx={{ textTransform: 'none', fontSize: '0.7rem', color: '#8ab4f8', borderColor: '#5f6368' }}
                  >
                    Restore Cell
                  </Button>
                </Box>
                <InlineCellDiffView oldText={rem.oldSource} newText="" testId={`removed-diff-${rem.cellId}`} />
              </Box>
            ))}
          </Box>
        </Collapse>
      )}
    </Paper>
  );
}
