import React, { useMemo, useState } from 'react';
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
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
} from '@mui/material';
import { Check, Copy, Download, ExternalLink, FileCode, FileSpreadsheet, FileText, Image as ImageIcon, X } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import { sanitizeMarkdownMath } from '../common/MarkdownWithTimestamps';
import { downloadWorkspaceFile, useWorkspaceFilePreview } from '../../hooks/useWorkspaceFilePreview';

function DatasetTablePreview({ preview, colabDark }) {
  const [filterText, setFilterText] = useState('');
  const columns = preview?.columns || [];
  const rows = preview?.rows || [];
  const filteredRows = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter((row) => row.some((cell) => String(cell || '').toLowerCase().includes(q)));
  }, [rows, filterText]);

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.25, height: '100%' }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          <Chip size="small" label={`${columns.length} columns`} />
          <Chip
            size="small"
            label={preview.truncated ? `Showing ${rows.length} of ${preview.total_rows} rows` : `${preview.total_rows} rows`}
          />
        </Box>
        <TextField
          size="small"
          label="Filter rows"
          value={filterText}
          onChange={(e) => setFilterText(e.target.value)}
          sx={{ minWidth: 220 }}
        />
      </Box>
      <TableContainer component={Paper} elevation={0} sx={{ maxHeight: '62vh', border: `1px solid ${colabDark ? '#3c4043' : '#e2e8f0'}` }}>
        <Table stickyHeader size="small" aria-label={`Dataset preview for ${preview.filename}`}>
          <TableHead>
            <TableRow>
              <TableCell sx={{ fontWeight: 700, width: 48 }}>#</TableCell>
              {columns.map((col, idx) => (
                <TableCell key={`${col}-${idx}`} sx={{ fontWeight: 700, whiteSpace: 'nowrap' }}>
                  {col}
                </TableCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {filteredRows.map((row, rIdx) => (
              <TableRow key={rIdx} hover>
                <TableCell sx={{ color: 'text.secondary', fontSize: '0.75rem' }}>{rIdx + 1}</TableCell>
                {columns.map((_, cIdx) => (
                  <TableCell key={cIdx} sx={{ fontSize: '0.8rem', whiteSpace: 'nowrap', maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {row[cIdx] ?? ''}
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </Box>
  );
}

export default function WorkspaceFileViewerModal({ open, filename, baseStudioUrl, colabDark = false, onClose }) {
  const { preview, blobUrl, loading, error } = useWorkspaceFilePreview(open ? baseStudioUrl : '', open ? filename : '');
  const [pdfTab, setPdfTab] = useState('pdf');
  const [copied, setCopied] = useState(false);

  const kind = preview?.kind || '';
  const icon = kind === 'table' ? <FileSpreadsheet size={16} /> : kind === 'image' ? <ImageIcon size={16} /> : kind === 'text' ? <FileCode size={16} /> : <FileText size={16} />;

  const handleCopyText = async () => {
    if (!preview?.content) return;
    try {
      await navigator.clipboard.writeText(preview.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {}
  };

  return (
    <Dialog
      open={Boolean(open && filename)}
      onClose={onClose}
      maxWidth="lg"
      fullWidth
      aria-labelledby="workspace-file-viewer-title"
      slotProps={{
        paper: {
          sx: {
            bgcolor: colabDark ? '#202124' : '#ffffff',
            color: colabDark ? '#e8eaed' : '#0f172a',
            border: `1px solid ${colabDark ? '#3c4043' : '#e2e8f0'}`,
            borderRadius: '12px',
          },
        },
      }}
    >
      <DialogTitle id="workspace-file-viewer-title" sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, py: 1.25 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
          {icon}
          <Typography variant="subtitle1" noWrap sx={{ fontWeight: 700 }}>{filename}</Typography>
          {preview?.size_bytes != null && <Chip size="small" label={`${(preview.size_bytes / 1024).toFixed(1)} KB`} />}
          {preview?.page_count > 0 && <Chip size="small" label={`${preview.page_count} ${preview.page_count === 1 ? 'page' : 'pages'}`} />}
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          {kind === 'pdf' && (
            <ToggleButtonGroup size="small" exclusive value={pdfTab} onChange={(_, val) => val && setPdfTab(val)} aria-label="PDF view mode">
              <ToggleButton value="pdf" sx={{ textTransform: 'none', py: 0.25, px: 1 }}>PDF</ToggleButton>
              <ToggleButton value="text" sx={{ textTransform: 'none', py: 0.25, px: 1 }}>Extracted Text</ToggleButton>
            </ToggleButtonGroup>
          )}
          {preview?.content && (
            <Button size="small" variant="outlined" startIcon={copied ? <Check size={13} /> : <Copy size={13} />} onClick={handleCopyText} sx={{ textTransform: 'none' }}>
              {copied ? 'Copied' : 'Copy'}
            </Button>
          )}
          {blobUrl && (
            <Button size="small" variant="outlined" component="a" href={blobUrl} target="_blank" rel="noopener noreferrer" startIcon={<ExternalLink size={13} />} sx={{ textTransform: 'none' }}>
              New Tab
            </Button>
          )}
          <Button size="small" variant="contained" startIcon={<Download size={13} />} onClick={() => downloadWorkspaceFile(baseStudioUrl, filename)} sx={{ textTransform: 'none' }}>
            Download
          </Button>
          <IconButton size="small" onClick={onClose} aria-label="Close file viewer">
            <X size={16} />
          </IconButton>
        </Box>
      </DialogTitle>

      <DialogContent dividers sx={{ minHeight: '60vh', p: 2 }}>
        {loading && (
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '45vh', gap: 1.5 }}>
            <CircularProgress size={22} />
            <Typography variant="body2">Loading preview...</Typography>
          </Box>
        )}
        {!loading && error && <Alert severity="error">{error}</Alert>}
        {!loading && !error && preview && (
          <>
            {kind === 'pdf' && pdfTab === 'pdf' && blobUrl && (
              <Box component="iframe" title={`PDF preview of ${filename}`} src={blobUrl} sx={{ width: '100%', height: '68vh', border: 0, borderRadius: 1 }} />
            )}
            {kind === 'pdf' && (pdfTab === 'text' || !blobUrl) && (
              <Box sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace', fontSize: '0.84rem', lineHeight: 1.55, p: 1.5, borderRadius: 1, bgcolor: colabDark ? '#17181b' : '#f8fafc' }}>
                {preview.content}
              </Box>
            )}
            {kind === 'table' && <DatasetTablePreview preview={preview} colabDark={colabDark} />}
            {kind === 'markdown' && (
              <Box sx={{ p: 1, '& pre': { overflowX: 'auto', p: 1.5, borderRadius: 1, bgcolor: colabDark ? '#17181b' : '#f1f5f9' } }}>
                <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
                  {sanitizeMarkdownMath(preview.content || '')}
                </ReactMarkdown>
              </Box>
            )}
            {(kind === 'text' || kind === 'document') && (
              <Box sx={{ whiteSpace: 'pre-wrap', fontFamily: kind === 'text' ? 'monospace' : 'inherit', fontSize: '0.85rem', lineHeight: 1.6, p: 1.5, borderRadius: 1, bgcolor: colabDark ? '#17181b' : '#f8fafc' }}>
                {preview.content || 'This file is empty.'}
              </Box>
            )}
            {kind === 'image' && blobUrl && (
              <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '45vh' }}>
                <img src={blobUrl} alt={filename} style={{ maxWidth: '100%', maxHeight: '66vh', objectFit: 'contain', borderRadius: 6 }} />
              </Box>
            )}
            {kind === 'binary' && (
              <Alert severity="info">
                Inline preview is not available for `{preview.extension || 'binary'}` files. Use Download above to open it locally.
              </Alert>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
