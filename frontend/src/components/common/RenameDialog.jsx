import React, { useState, useEffect } from 'react';
import {
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  TextField,
  Button,
  Box,
  Typography,
  Alert,
  CircularProgress
} from '@mui/material';
import { Edit3 } from 'lucide-react';

/**
 * Shared dialog shell for renaming courses, lectures, or similar workspace entities.
 * Preserves per-entity copy, validation rules, error messages, and optional footer preview.
 */
export default function RenameDialog({
  open,
  onClose,
  initialValue = '',
  title = 'Rename',
  description = '',
  fieldLabel = 'Name',
  minLength = 2,
  maxLength = 255,
  tooShortText,
  helperTextFormatter,
  defaultErrorMessage = 'Failed to rename. Please try again.',
  onSubmitName,
  renderPreview,
  currentTheme,
  useOutlinedThemeStyles = false,
  actionsPb = 2.5
}) {
  const [value, setValue] = useState(initialValue);
  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (open) {
      setValue(initialValue);
      setError('');
      setIsSubmitting(false);
    }
  }, [open, initialValue]);

  const trimmed = value.trim();
  const isUnchanged = trimmed === initialValue.trim();
  const isTooShort = trimmed.length < minLength;
  const isInvalid = !trimmed || isTooShort || isUnchanged;

  const handleSubmit = async (e) => {
    if (e) e.preventDefault();
    if (isInvalid || isSubmitting) return;

    setIsSubmitting(true);
    setError('');
    try {
      await onSubmitName(trimmed);
      onClose();
    } catch (err) {
      setError(err?.message || defaultErrorMessage);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !isInvalid && !isSubmitting) {
      e.preventDefault();
      handleSubmit();
    }
  };

  const helperText =
    trimmed && isTooShort && tooShortText
      ? tooShortText
      : typeof helperTextFormatter === 'function'
        ? helperTextFormatter({ value, trimmed, maxLength })
        : `${value.length} / ${maxLength} characters`;

  const primary = currentTheme?.palette?.primary || '#0075ed';
  const primaryHover = currentTheme?.palette?.primaryHover || '#005bb5';
  const textSecondary = currentTheme?.palette?.textSecondary || 'text.secondary';

  return (
    <Dialog
      open={Boolean(open)}
      onClose={isSubmitting ? undefined : onClose}
      maxWidth="sm"
      fullWidth
      slotProps={{
        paper: {
          sx: {
            bgcolor: currentTheme?.palette?.cardBg || 'background.paper',
            color: currentTheme?.palette?.textPrimary || 'text.primary',
            border: `1px solid ${currentTheme?.palette?.cardBorder || 'var(--border-color)'}`,
            borderRadius: 3,
            boxShadow: currentTheme?.palette?.cardShadow || 4,
            p: 0.5
          }
        }
      }}
    >
      <form onSubmit={handleSubmit}>
        <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1.2, pb: 1, fontWeight: 800 }}>
          <Box
            sx={{
              width: 34,
              height: 34,
              borderRadius: '10px',
              bgcolor: 'var(--highlight-bg)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              border: '1px solid rgba(0, 117, 237, 0.2)'
            }}
          >
            <Edit3 size={18} color={primary} />
          </Box>
          <Typography variant="h6" component="div" sx={{ fontWeight: 800, fontSize: '1.1rem' }}>
            {title}
          </Typography>
        </DialogTitle>

        <DialogContent sx={{ pt: 1 }}>
          {error && (
            <Alert severity="error" sx={{ mb: 2, borderRadius: 2 }}>
              {error}
            </Alert>
          )}

          {description && (
            <Typography variant="body2" sx={{ color: textSecondary, mb: 2 }}>
              {description}
            </Typography>
          )}

          <TextField
            autoFocus
            fullWidth
            label={fieldLabel}
            variant="outlined"
            size="medium"
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
              if (error) setError('');
            }}
            onKeyDown={handleKeyDown}
            disabled={isSubmitting}
            error={Boolean(tooShortText && trimmed && isTooShort)}
            helperText={helperText}
            slotProps={{
              htmlInput: { maxLength },
              formHelperText: {
                sx: useOutlinedThemeStyles
                  ? { textAlign: 'right', color: textSecondary }
                  : { textAlign: 'right', mr: 0 }
              }
            }}
            sx={
              useOutlinedThemeStyles
                ? {
                    '& .MuiOutlinedInput-root': {
                      bgcolor: 'var(--input-bg, transparent)',
                      color: currentTheme?.palette?.textPrimary || 'inherit',
                      borderRadius: 2,
                      '& fieldset': { borderColor: currentTheme?.palette?.cardBorder || 'var(--border-color)' },
                      '&:hover fieldset': { borderColor: primary },
                      '&.Mui-focused fieldset': { borderColor: primary }
                    },
                    '& .MuiInputLabel-root': {
                      color: textSecondary,
                      '&.Mui-focused': { color: primary }
                    }
                  }
                : {
                    '& .MuiOutlinedInput-root': { borderRadius: 2 }
                  }
            }
          />

          {typeof renderPreview === 'function' && renderPreview({ value, trimmed })}
        </DialogContent>

        <DialogActions sx={{ px: 3, pb: actionsPb, pt: 1, gap: 1 }}>
          <Button
            onClick={onClose}
            disabled={isSubmitting}
            sx={{
              textTransform: 'none',
              fontWeight: useOutlinedThemeStyles ? 600 : 700,
              color: textSecondary,
              borderRadius: 2,
              ...(useOutlinedThemeStyles ? { px: 2 } : {})
            }}
          >
            Cancel
          </Button>
          <Button
            type="submit"
            variant="contained"
            disabled={isInvalid || isSubmitting}
            startIcon={isSubmitting ? <CircularProgress size={16} color="inherit" /> : null}
            sx={{
              textTransform: 'none',
              fontWeight: 700,
              borderRadius: 2,
              px: 2.5,
              bgcolor: primary,
              ...(useOutlinedThemeStyles ? { color: '#ffffff' } : {}),
              '&:hover': { bgcolor: primaryHover },
              ...(useOutlinedThemeStyles
                ? {
                    '&.Mui-disabled': {
                      bgcolor: 'rgba(0, 117, 237, 0.3)',
                      color: 'rgba(255, 255, 255, 0.5)'
                    }
                  }
                : {})
            }}
          >
            {isSubmitting ? 'Saving...' : 'Save Changes'}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
