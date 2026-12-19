import React, { useState } from 'react';
import {
  Box,
  IconButton,
  Menu,
  MenuItem,
  ListItemIcon,
  ListItemText,
  Tooltip,
  Dialog,
  DialogTitle,
  DialogContent,
  Typography,
} from '@mui/material';
import { MoreVertical, Copy, Eraser, Maximize2, Link2, Check, X } from 'lucide-react';
import { extractCellOutputText, buildFullscreenOutputUrl } from '../../utils/notebookOutputUtils';

export function CellOutputActionsMenu({ cellIdx, outputs, onClearOutput, onOpenFullscreen }) {
  const [anchorEl, setAnchorEl] = useState(null);
  const [copiedMode, setCopiedMode] = useState(null);

  const copyText = async (text, mode) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedMode(mode);
      setTimeout(() => setCopiedMode(null), 1600);
    } catch {
      // Clipboard API unavailable in restricted context
    }
    setAnchorEl(null);
  };

  return (
    <Box sx={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', mb: 0.25 }}>
      <Tooltip title="Output actions">
        <IconButton
          size="small"
          aria-label={`Cell ${cellIdx + 1} output actions`}
          onClick={(e) => setAnchorEl(e.currentTarget)}
          sx={{ p: 0.35, color: '#64748b', '&:hover': { color: '#0f172a', bgcolor: 'rgba(15,23,42,0.06)' } }}
        >
          <MoreVertical size={14} />
        </IconButton>
      </Tooltip>
      <Menu
        anchorEl={anchorEl}
        open={Boolean(anchorEl)}
        onClose={() => setAnchorEl(null)}
        slotProps={{
          paper: {
            sx: { minWidth: 210, borderRadius: 1.5 },
          },
        }}
      >
        <MenuItem onClick={() => copyText(extractCellOutputText(outputs), 'output')}>
          <ListItemIcon>
            {copiedMode === 'output' ? <Check size={15} color="#059669" /> : <Copy size={15} />}
          </ListItemIcon>
          <ListItemText primary={copiedMode === 'output' ? 'Copied output' : 'Copy cell output'} />
        </MenuItem>
        <MenuItem
          onClick={() => {
            setAnchorEl(null);
            onClearOutput(cellIdx);
          }}
        >
          <ListItemIcon>
            <Eraser size={15} />
          </ListItemIcon>
          <ListItemText primary="Clear selected output" />
        </MenuItem>
        <MenuItem
          onClick={() => {
            setAnchorEl(null);
            onOpenFullscreen(cellIdx);
          }}
        >
          <ListItemIcon>
            <Maximize2 size={15} />
          </ListItemIcon>
          <ListItemText primary="View output fullscreen" />
        </MenuItem>
        <MenuItem onClick={() => copyText(buildFullscreenOutputUrl(cellIdx), 'link')}>
          <ListItemIcon>
            {copiedMode === 'link' ? <Check size={15} color="#059669" /> : <Link2 size={15} />}
          </ListItemIcon>
          <ListItemText primary={copiedMode === 'link' ? 'Copied fullscreen link' : 'Copy link to fullscreen output'} />
        </MenuItem>
      </Menu>
    </Box>
  );
}

export function CellOutputFullscreenDialog({ open, cellIdx, onClose, children }) {
  return (
    <Dialog
      open={open}
      onClose={onClose}
      fullScreen
      slotProps={{
        paper: {
          sx: { bgcolor: '#f8fafc', color: '#0f172a' },
        },
      }}
    >
      <DialogTitle
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          py: 1.25,
          px: 2.5,
          bgcolor: '#ffffff',
          borderBottom: '1px solid #e2e8f0',
        }}
      >
        <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
          Cell {typeof cellIdx === 'number' ? cellIdx + 1 : ''} Output — Fullscreen
        </Typography>
        <IconButton size="small" onClick={onClose} aria-label="Close fullscreen output">
          <X size={18} />
        </IconButton>
      </DialogTitle>
      <DialogContent sx={{ p: 2.5 }}>{children}</DialogContent>
    </Dialog>
  );
}
