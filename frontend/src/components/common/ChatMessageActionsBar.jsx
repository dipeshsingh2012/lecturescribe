import React from 'react';
import { Box, Button, Tooltip } from '@mui/material';
import { Check, Copy, Edit3, RotateCcw } from 'lucide-react';

export default function ChatMessageActionsBar({
  copied = false,
  onCopy,
  copyAriaLabel = 'Copy message',
  canEdit = false,
  editDisabled = false,
  onEdit,
  editAriaLabel = 'Edit message',
  canRetry = true,
  retryDisabled = false,
  onRetry,
  retryAriaLabel = 'Retry AI prompt',
  inverted = false
}) {
  const baseColor = inverted ? 'rgba(255, 255, 255, 0.88)' : '#64748b';
  const hoverBg = inverted ? 'rgba(255, 255, 255, 0.14)' : 'rgba(15, 23, 42, 0.06)';
  const hoverColor = inverted ? '#ffffff' : '#0f172a';
  const copiedColor = inverted ? '#bbf7d0' : '#059669';
  const borderColor = inverted ? 'rgba(255, 255, 255, 0.2)' : 'rgba(148, 163, 184, 0.22)';

  const btnSx = (activeColor) => ({
    textTransform: 'none',
    fontSize: '0.72rem',
    fontWeight: 600,
    py: 0.15,
    px: 0.75,
    minWidth: 0,
    color: activeColor || baseColor,
    '&:hover': { bgcolor: hoverBg, color: hoverColor }
  });

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'flex-end',
        gap: 0.5,
        mt: 1,
        pt: 0.6,
        borderTop: `1px solid ${borderColor}`
      }}
    >
      <Tooltip title={copied ? 'Copied' : 'Copy message'}>
        <Button
          size="small"
          data-testid="copy-chat-message-btn"
          aria-label={copyAriaLabel}
          startIcon={copied ? <Check size={12} /> : <Copy size={12} />}
          onClick={onCopy}
          sx={btnSx(copied ? copiedColor : null)}
        >
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </Tooltip>
      {canEdit && (
        <Tooltip title="Edit & resend from this turn">
          <span>
            <Button
              size="small"
              data-testid="edit-chat-message-btn"
              aria-label={editAriaLabel}
              disabled={editDisabled}
              startIcon={<Edit3 size={12} />}
              onClick={onEdit}
              sx={btnSx(null)}
            >
              Edit
            </Button>
          </span>
        </Tooltip>
      )}
      {canRetry && (
        <Tooltip title="Rewind & retry this prompt">
          <span>
            <Button
              size="small"
              data-testid="retry-chat-message-btn"
              aria-label={retryAriaLabel}
              disabled={retryDisabled}
              startIcon={<RotateCcw size={12} />}
              onClick={onRetry}
              sx={btnSx(null)}
            >
              Retry
            </Button>
          </span>
        </Tooltip>
      )}
    </Box>
  );
}
