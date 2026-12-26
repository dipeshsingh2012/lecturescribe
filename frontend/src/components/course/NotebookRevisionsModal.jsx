import React, { useEffect, useMemo, useState } from 'react';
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
  Paper,
  TextField,
  Typography,
} from '@mui/material';
import { BookmarkPlus, History, Play, RotateCcw, X } from 'lucide-react';
import { computeNotebookCellDiff } from '../../utils/notebookDiff';
import InlineCellDiffView from './InlineCellDiffView';

const SOURCE_LABELS = {
  agent_auto: { label: 'Auto (Pre-AI)', color: '#8ab4f8', bg: 'rgba(138, 180, 248, 0.14)' },
  manual: { label: 'Manual', color: '#34d399', bg: 'rgba(52, 211, 153, 0.14)' },
  pre_restore: { label: 'Pre-Restore', color: '#fbbf24', bg: 'rgba(251, 191, 36, 0.14)' },
};

export default function NotebookRevisionsModal({
  open,
  revisions = [],
  currentCells = [],
  loading = false,
  saving = false,
  restoringId = null,
  error = null,
  onClose,
  onSaveCheckpoint,
  onRestoreRevision,
  onRestoreAndRunAll,
}) {
  const ordered = useMemo(() => [...revisions].reverse(), [revisions]);
  const [selectedId, setSelectedId] = useState(null);
  const [checkpointLabel, setCheckpointLabel] = useState('');

  useEffect(() => {
    if (ordered.length > 0 && (!selectedId || !ordered.some((r) => r.revision_id === selectedId))) {
      setSelectedId(ordered[0].revision_id);
    }
  }, [ordered, selectedId]);

  const selectedRev = useMemo(
    () => ordered.find((r) => r.revision_id === selectedId) || ordered[0] || null,
    [ordered, selectedId]
  );

  // Diff from current live cells -> selected revision (shows what restoring will change)
  const restoreDiff = useMemo(() => {
    if (!selectedRev) return null;
    return computeNotebookCellDiff(currentCells, selectedRev.cells || []);
  }, [currentCells, selectedRev]);

  const handleSave = async () => {
    const saved = await onSaveCheckpoint?.(checkpointLabel);
    if (saved?.revision_id) {
      setCheckpointLabel('');
      setSelectedId(saved.revision_id);
    }
  };

  return (
    <Dialog
      open={Boolean(open)}
      onClose={onClose}
      maxWidth="lg"
      fullWidth
      aria-labelledby="notebook-revisions-title"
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
        id="notebook-revisions-title"
        sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', py: 1.25 }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <History size={18} color="#8ab4f8" />
          <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
            Notebook Revision History ({revisions.length})
          </Typography>
        </Box>
        <IconButton size="small" onClick={onClose} aria-label="Close revision history" sx={{ color: '#9aa0a6' }}>
          <X size={16} />
        </IconButton>
      </DialogTitle>

      <DialogContent dividers sx={{ borderColor: '#3c4043', p: 2, display: 'flex', flexDirection: 'column', gap: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <TextField
            size="small"
            fullWidth
            label="Checkpoint Label"
            placeholder="e.g., Working Task 1 & 2 before ANOVA"
            value={checkpointLabel}
            onChange={(e) => setCheckpointLabel(e.target.value)}
            slotProps={{ input: { sx: { color: '#e8eaed', fontSize: '0.82rem' } } }}
            sx={{
              '& .MuiInputLabel-root': { color: '#9aa0a6' },
              '& .MuiOutlinedInput-notchedOutline': { borderColor: '#5f6368' },
            }}
          />
          <Button
            variant="contained"
            size="small"
            disabled={saving}
            startIcon={saving ? <CircularProgress size={13} color="inherit" /> : <BookmarkPlus size={14} />}
            onClick={handleSave}
            sx={{
              textTransform: 'none',
              fontWeight: 700,
              minWidth: 155,
              height: 38,
              color: '#ffffff',
              bgcolor: '#1a73e8',
              '&:hover': { bgcolor: '#1b66c9' },
              '&.Mui-disabled': { bgcolor: '#1a73e8', color: '#ffffff', opacity: 0.72 }
            }}
          >
            {saving ? 'Saving…' : 'Save Checkpoint'}
          </Button>
        </Box>

        {error && <Alert severity="error">{error}</Alert>}

        {loading ? (
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', py: 6, gap: 1.5 }}>
            <CircularProgress size={20} />
            <Typography variant="body2">Loading revision history…</Typography>
          </Box>
        ) : ordered.length === 0 ? (
          <Paper elevation={0} sx={{ p: 3, bgcolor: '#282a2c', border: '1px solid #3c4043', borderRadius: 2, textAlign: 'center' }}>
            <Typography variant="body2" sx={{ color: '#9aa0a6' }}>
              No revisions saved yet. Revisions are created automatically before every AI edit, or click <strong>Save Checkpoint</strong> above.
            </Typography>
          </Paper>
        ) : (
          <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '290px 1fr' }, gap: 2, minHeight: 340 }}>
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.75, maxHeight: 460, overflowY: 'auto', pr: 0.5 }}>
              {ordered.map((rev) => {
                const isSelected = selectedRev?.revision_id === rev.revision_id;
                const meta = SOURCE_LABELS[rev.source] || SOURCE_LABELS.manual;
                return (
                  <Paper
                    key={rev.revision_id}
                    elevation={0}
                    data-testid={`revision-item-v${rev.version}`}
                    onClick={() => setSelectedId(rev.revision_id)}
                    sx={{
                      p: 1.25,
                      cursor: 'pointer',
                      bgcolor: isSelected ? '#303134' : '#282a2c',
                      border: `1px solid ${isSelected ? '#8ab4f8' : '#3c4043'}`,
                      borderRadius: 1.5,
                    }}
                  >
                    <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 0.5, mb: 0.4 }}>
                      <Typography variant="caption" sx={{ fontWeight: 800, color: '#e8eaed' }}>
                        v{rev.version} · {rev.cell_count} cell(s)
                      </Typography>
                      <Chip size="small" label={meta.label} sx={{ height: 18, fontSize: '0.64rem', bgcolor: meta.bg, color: meta.color, fontWeight: 700 }} />
                    </Box>
                    <Typography variant="caption" sx={{ color: '#bdc1c6', display: 'block', fontWeight: 600 }}>
                      {rev.label}
                    </Typography>
                    <Typography variant="caption" sx={{ color: '#9aa0a6', fontSize: '0.66rem' }}>
                      {rev.created_at ? new Date(rev.created_at).toLocaleString() : ''}
                    </Typography>
                  </Paper>
                );
              })}
            </Box>

            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.25, maxHeight: 460, overflowY: 'auto', minWidth: 0 }}>
              {selectedRev && (
                <>
                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
                    <Box>
                      <Typography variant="subtitle2" sx={{ fontWeight: 700, color: '#e8eaed' }}>
                        Diff: Current Notebook → v{selectedRev.version} ({selectedRev.label})
                      </Typography>
                      {restoreDiff?.summary && (
                        <Typography variant="caption" sx={{ color: '#9aa0a6' }}>
                          {restoreDiff.summary.hasChanges
                            ? `${restoreDiff.summary.modifiedCount} modified · ${restoreDiff.summary.addedCount} restored/added · ${restoreDiff.summary.removedCount} removed (+${restoreDiff.summary.totalAddedLines} / -${restoreDiff.summary.totalRemovedLines})`
                            : 'Identical to current notebook.'}
                        </Typography>
                      )}
                    </Box>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                      <Button
                        variant="contained"
                        size="small"
                        disabled={restoringId === selectedRev.revision_id}
                        startIcon={restoringId === selectedRev.revision_id ? <CircularProgress size={13} color="inherit" /> : <RotateCcw size={13} />}
                        onClick={() => onRestoreRevision?.(selectedRev.revision_id)}
                        sx={{
                          textTransform: 'none',
                          fontWeight: 700,
                          color: '#ffffff',
                          bgcolor: '#1e8e3e',
                          '&:hover': { bgcolor: '#188038' },
                          '&.Mui-disabled': { bgcolor: '#1e8e3e', color: '#ffffff', opacity: 0.72 }
                        }}
                      >
                        {restoringId === selectedRev.revision_id ? 'Restoring…' : `Restore v${selectedRev.version}`}
                      </Button>
                      {typeof onRestoreAndRunAll === 'function' && (
                        <Button
                          variant="outlined"
                          size="small"
                          disabled={restoringId === selectedRev.revision_id}
                          startIcon={<Play size={12} />}
                          onClick={() => onRestoreAndRunAll(selectedRev.revision_id)}
                          sx={{
                            textTransform: 'none',
                            fontWeight: 700,
                            color: '#8ab4f8',
                            borderColor: '#5f6368',
                            '&:hover': { bgcolor: '#303134', borderColor: '#8ab4f8' }
                          }}
                        >
                          Restore &amp; Run All
                        </Button>
                      )}
                    </Box>
                  </Box>

                  {restoreDiff?.summary?.hasChanges ? (
                    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                      {Object.values(restoreDiff.cellChangesById).map((chg) => (
                        <InlineCellDiffView
                          key={chg.cellId}
                          oldText={chg.oldSource}
                          newText={chg.newSource}
                          testId={`rev-diff-${chg.cellId}`}
                        />
                      ))}
                      {restoreDiff.removedCells.map((rem) => (
                        <InlineCellDiffView
                          key={`rem-${rem.cellId}`}
                          oldText={rem.oldSource}
                          newText=""
                          testId={`rev-rem-${rem.cellId}`}
                        />
                      ))}
                    </Box>
                  ) : (
                    <Paper elevation={0} sx={{ p: 2, bgcolor: '#282a2c', border: '1px solid #3c4043', borderRadius: 1.5 }}>
                      <Typography variant="caption" sx={{ color: '#9aa0a6' }}>
                        No differences between this revision and your current notebook.
                      </Typography>
                    </Paper>
                  )}
                </>
              )}
            </Box>
          </Box>
        )}
      </DialogContent>
    </Dialog>
  );
}
