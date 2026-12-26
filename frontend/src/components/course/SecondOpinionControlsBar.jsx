import React from 'react';
import {
  Box,
  Button,
  Chip,
  Collapse,
  FormControl,
  FormControlLabel,
  InputLabel,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography,
} from '@mui/material';
import { History, RefreshCw, SlidersHorizontal, Square } from 'lucide-react';

const REVIEWER_OPTIONS = [
  { value: 'auto', label: 'Auto (Different Model Family)' },
  { value: 'openai/gpt-oss-120b', label: 'Groq GPT-OSS 120B' },
  { value: 'qwen/qwen3.8-27b', label: 'Groq Qwen 3.8 27B' },
  { value: 'gemini-3-flash-preview', label: 'Gemini 3 Flash Preview' },
  { value: 'gemini-4-hydrogen', label: 'Gemini 4 Hydrogen' },
];

const DARK_SELECT_SX = {
  color: '#f1f5f9',
  bgcolor: '#202124',
  fontSize: '0.8rem',
  '& .MuiOutlinedInput-notchedOutline': { borderColor: '#64748b' },
  '&:hover .MuiOutlinedInput-notchedOutline': { borderColor: '#93c5fd' },
  '& .MuiSelect-icon': { color: '#e2e8f0' },
};

const DARK_MENU_PROPS = {
  slotProps: {
    paper: {
      sx: {
        bgcolor: '#282a2c',
        color: '#f1f5f9',
        border: '1px solid #475569',
        '& .MuiMenuItem-root:hover': { bgcolor: 'rgba(147, 197, 253, 0.14)' },
        '& .MuiMenuItem-root.Mui-selected': { bgcolor: 'rgba(59, 130, 246, 0.24)', color: '#ffffff' },
      },
    },
  },
};

export default function SecondOpinionControlsBar({
  loading,
  hasReport,
  settingsOpen,
  onToggleSettings,
  freshKernelRerun,
  onFreshKernelChange,
  reviewerModel,
  onReviewerModelChange,
  focusNotes,
  onFocusNotesChange,
  authorModel,
  history = [],
  selectedVersion,
  reportVersion,
  onSelectVersion,
  scoreDelta,
  prevVersion,
  onRun,
  onStop,
}) {
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.25 }}>
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 1,
          p: 1.25,
          bgcolor: '#282a2c',
          border: '1px solid #3c4043',
          borderRadius: 2,
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          {history.length > 0 ? (
            <>
              <History size={15} color="#cbd5e1" />
              <FormControl size="small" sx={{ minWidth: 240 }}>
                <InputLabel id="second-opinion-version-label" sx={{ color: '#cbd5e1', '&.Mui-focused': { color: '#93c5fd' } }}>
                  Audit Version
                </InputLabel>
                <Select
                  labelId="second-opinion-version-label"
                  label="Audit Version"
                  value={reportVersion ?? selectedVersion ?? history[history.length - 1].version}
                  onChange={(e) => onSelectVersion?.(Number(e.target.value))}
                  MenuProps={DARK_MENU_PROPS}
                  sx={DARK_SELECT_SX}
                >
                  {[...history].reverse().map((item, idx) => (
                    <MenuItem key={item.audit_id || `v-${item.version}`} value={item.version}>
                      {`v${item.version}${idx === 0 ? ' (Latest)' : ''} — ${item.overall_score ?? 0}/100 · ${item.reviewer_model || 'Reviewer'}`}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
              {scoreDelta !== null && prevVersion !== null && (
                <Chip
                  size="small"
                  data-testid="second-opinion-score-delta"
                  label={scoreDelta === 0 ? `Same score as v${prevVersion}` : `${scoreDelta > 0 ? '+' : ''}${scoreDelta} vs v${prevVersion}`}
                  sx={{
                    fontWeight: 700,
                    bgcolor: scoreDelta > 0 ? 'rgba(16, 185, 129, 0.22)' : scoreDelta < 0 ? 'rgba(239, 68, 68, 0.22)' : '#334155',
                    color: scoreDelta > 0 ? '#6ee7b7' : scoreDelta < 0 ? '#fca5a5' : '#e2e8f0',
                    border: scoreDelta > 0 ? '1px solid rgba(110, 231, 183, 0.4)' : scoreDelta < 0 ? '1px solid rgba(252, 165, 165, 0.4)' : '1px solid #475569',
                  }}
                />
              )}
            </>
          ) : (
            <Typography variant="caption" sx={{ color: '#cbd5e1', fontWeight: 600 }}>
              Independent cross-model audit with zero authoring chat bias.
            </Typography>
          )}
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          <Button
            size="small"
            variant="outlined"
            startIcon={<SlidersHorizontal size={13} />}
            onClick={onToggleSettings}
            aria-label="Toggle audit settings"
            sx={{
              textTransform: 'none',
              fontSize: '0.75rem',
              fontWeight: 600,
              color: settingsOpen ? '#93c5fd' : '#e2e8f0',
              borderColor: settingsOpen ? '#93c5fd' : '#64748b',
              '&:hover': { bgcolor: 'rgba(147, 197, 253, 0.12)', borderColor: '#93c5fd' },
            }}
          >
            Settings
          </Button>
          {loading ? (
            <Button
              variant="outlined"
              color="error"
              size="small"
              startIcon={<Square size={13} />}
              onClick={onStop}
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                minWidth: 96,
                color: '#fca5a5',
                borderColor: 'rgba(248, 113, 113, 0.7)',
                '&:hover': { bgcolor: 'rgba(239, 68, 68, 0.16)', borderColor: '#f87171' },
              }}
            >
              Stop
            </Button>
          ) : (
            <Button
              variant="contained"
              size="small"
              startIcon={<RefreshCw size={13} />}
              onClick={onRun}
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                minWidth: 112,
                color: '#ffffff',
                bgcolor: '#1a73e8',
                '&:hover': { bgcolor: '#1b66c9' },
              }}
            >
              {hasReport ? 'Re-Audit' : 'Run Audit'}
            </Button>
          )}
        </Box>
      </Box>

      <Collapse in={settingsOpen}>
        <Box
          sx={{
            p: 1.5,
            bgcolor: '#282a2c',
            border: '1px solid #3c4043',
            borderRadius: 2,
            display: 'flex',
            flexDirection: 'column',
            gap: 1.25,
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1.5 }}>
            <FormControlLabel
              control={
                <Switch
                  size="small"
                  checked={freshKernelRerun}
                  onChange={(e) => onFreshKernelChange(e.target.checked)}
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
              <InputLabel id="second-opinion-reviewer-label" sx={{ color: '#cbd5e1', '&.Mui-focused': { color: '#93c5fd' } }}>
                Reviewer Model
              </InputLabel>
              <Select
                labelId="second-opinion-reviewer-label"
                label="Reviewer Model"
                value={reviewerModel}
                onChange={(e) => onReviewerModelChange(e.target.value)}
                MenuProps={DARK_MENU_PROPS}
                sx={DARK_SELECT_SX}
              >
                {REVIEWER_OPTIONS.map((opt) => (
                  <MenuItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Box>
          <TextField
            size="small"
            fullWidth
            label="Optional Focus Notes"
            placeholder="e.g., Double-check Shapiro-Wilk per group, all 3 Excel tabs, and alpha=0.0001"
            value={focusNotes}
            onChange={(e) => onFocusNotesChange(e.target.value)}
            slotProps={{
              input: {
                sx: {
                  color: '#f1f5f9',
                  bgcolor: '#202124',
                  fontSize: '0.82rem',
                  '& input::placeholder': { color: '#94a3b8', opacity: 1 },
                },
              },
            }}
            sx={{
              '& .MuiInputLabel-root': { color: '#cbd5e1' },
              '& .MuiInputLabel-root.Mui-focused': { color: '#93c5fd' },
              '& .MuiOutlinedInput-notchedOutline': { borderColor: '#64748b' },
              '& .MuiOutlinedInput-root:hover .MuiOutlinedInput-notchedOutline': { borderColor: '#93c5fd' },
            }}
          />
          {authorModel && (
            <Typography variant="caption" sx={{ color: '#cbd5e1' }}>
              Authoring model: <strong style={{ color: '#f8fafc' }}>{authorModel}</strong> — Auto mode picks an independent model family with zero authoring chat bias.
            </Typography>
          )}
        </Box>
      </Collapse>
    </Box>
  );
}
