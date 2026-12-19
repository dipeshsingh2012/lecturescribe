import React, { useEffect, useState } from 'react';
import {
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  Box,
  Typography,
  Button,
  IconButton,
  Alert,
  Chip,
  CircularProgress,
  ToggleButtonGroup,
  ToggleButton,
} from '@mui/material';
import { X, Download, Copy, Check, FileText, Sparkles, Eye, Edit3, Columns2, Save } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import { sanitizeMarkdownMath } from '../common/MarkdownWithTimestamps';

function triggerDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

function downloadBase64Pdf(base64Data, filename) {
  const binary = atob(base64Data);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  triggerDownload(new Blob([bytes], { type: 'application/pdf' }), filename || 'Assignment_Report.pdf');
}

export default function NotebookReportModal({
  open,
  loading,
  error,
  reportData,
  onClose,
  onRegenerate,
  onSaveReport,
  onCompileEditedPdf,
}) {
  const [copied, setCopied] = useState(false);
  const [viewMode, setViewMode] = useState('split');
  const [editedMarkdown, setEditedMarkdown] = useState('');
  const [savingReport, setSavingReport] = useState(false);
  const [savedNotice, setSavedNotice] = useState(false);
  const [compilingPdf, setCompilingPdf] = useState(false);
  const [compileError, setCompileError] = useState(null);

  useEffect(() => {
    setEditedMarkdown(reportData?.report_markdown || '');
    setCompileError(null);
  }, [reportData?.report_markdown]);

  const isDirty = Boolean(reportData && editedMarkdown !== (reportData.report_markdown || ''));
  const figureMap = reportData?.figures && typeof reportData.figures === 'object' ? reportData.figures : {};

  const resolveFigureUrl = (uri) => {
    const raw = String(uri || '').trim();
    const match = raw.match(/^figure:\/\/([A-Za-z0-9_-]+)$/);
    if (match) {
      const b64 = figureMap[match[1]];
      return b64 ? `data:image/png;base64,${String(b64).replace(/\s+/g, '')}` : '';
    }
    return raw;
  };

  const markdownComponents = {
    img: ({ src, alt }) => {
      const resolved = resolveFigureUrl(src);
      if (!resolved) {
        return (
          <Box component="span" sx={{ display: 'block', my: 1.5, p: 1.5, textAlign: 'center', bgcolor: '#f1f5f9', border: '1px dashed #94a3b8', borderRadius: 1, color: '#475569', fontSize: '0.82rem', fontStyle: 'italic' }}>
            Figure unavailable in preview: {alt || 'Notebook figure'}
          </Box>
        );
      }
      return (
        <Box component="span" sx={{ display: 'block', my: 2, mx: 'auto', textAlign: 'center' }}>
          <img src={resolved} alt={alt || 'Report figure'} style={{ maxWidth: '100%', maxHeight: '320px', objectFit: 'contain', border: '1px solid #cbd5e1', borderRadius: 6, padding: 4, background: '#ffffff' }} />
          {alt && <Typography component="span" variant="caption" sx={{ display: 'block', mt: 0.75, color: '#475569', fontStyle: 'italic' }}>{alt}</Typography>}
        </Box>
      );
    },
  };

  const handleCopy = async () => {
    if (!editedMarkdown) return;
    try {
      await navigator.clipboard.writeText(editedMarkdown);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {}
  };

  const handleSave = async () => {
    if (!onSaveReport || !editedMarkdown.trim() || savingReport) return;
    setSavingReport(true);
    setCompileError(null);
    try {
      await onSaveReport(editedMarkdown);
      setSavedNotice(true);
      setTimeout(() => setSavedNotice(false), 2000);
    } catch (err) {
      setCompileError(err.message || 'Failed to save report.');
    } finally {
      setSavingReport(false);
    }
  };

  const handleDownloadPdf = async () => {
    if (!reportData) return;
    const needsCompile = isDirty || !reportData.pdf_base64;
    if (!needsCompile || !onCompileEditedPdf) {
      if (reportData.pdf_base64) downloadBase64Pdf(reportData.pdf_base64, reportData.pdf_filename);
      return;
    }
    setCompilingPdf(true);
    setCompileError(null);
    try {
      const compiled = await onCompileEditedPdf(editedMarkdown, figureMap);
      if (compiled?.pdf_base64) downloadBase64Pdf(compiled.pdf_base64, compiled.pdf_filename || reportData.pdf_filename);
    } catch (err) {
      setCompileError(err.message || 'Failed to re-compile edited PDF.');
    } finally {
      setCompilingPdf(false);
    }
  };

  const outlinedBtnSx = {
    textTransform: 'none',
    fontWeight: 600,
    color: '#0f172a',
    borderColor: '#94a3b8',
    bgcolor: '#ffffff',
    '&:hover': { bgcolor: '#f1f5f9', borderColor: '#475569' },
    '&.Mui-disabled': { color: '#94a3b8', borderColor: '#e2e8f0', bgcolor: '#f8fafc' },
  };

  return (
    <Dialog open={open} onClose={loading || compilingPdf ? undefined : onClose} maxWidth="lg" fullWidth slotProps={{ paper: { sx: { bgcolor: '#ffffff', color: '#0f172a', border: '1px solid #cbd5e1', borderRadius: 2 } } }}>
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', py: 1.5, px: 2.5, bgcolor: '#f8fafc', color: '#0f172a', borderBottom: '1px solid #e2e8f0', gap: 1, flexWrap: 'wrap' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          <Sparkles size={18} color="#2563eb" />
          <Typography variant="subtitle1" sx={{ fontWeight: 700, color: '#0f172a' }}>Academic Assignment Report</Typography>
          {reportData && !loading && (
            <Chip size="small" label={`${reportData.figures_embedded || 0} figures • ${reportData.executed_cells_count || 0} executed cells`} sx={{ height: 22, fontSize: '0.72rem', bgcolor: '#dcfce7', color: '#166534', border: '1px solid #86efac', fontWeight: 700 }} />
          )}
          {isDirty && <Chip size="small" label="Edited" sx={{ height: 22, fontSize: '0.7rem', bgcolor: '#fef3c7', color: '#92400e', border: '1px solid #fcd34d', fontWeight: 700 }} />}
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          {reportData && !loading && (
            <ToggleButtonGroup size="small" exclusive value={viewMode} onChange={(_, v) => v && setViewMode(v)} aria-label="Report view mode" sx={{ bgcolor: '#ffffff' }}>
              <ToggleButton value="preview" aria-label="Preview mode" sx={{ px: 1.1, py: 0.3, textTransform: 'none', fontSize: '0.74rem', color: '#334155' }}><Eye size={13} style={{ marginRight: 4 }} /> Preview</ToggleButton>
              <ToggleButton value="split" aria-label="Split editor mode" sx={{ px: 1.1, py: 0.3, textTransform: 'none', fontSize: '0.74rem', color: '#334155' }}><Columns2 size={13} style={{ marginRight: 4 }} /> Split</ToggleButton>
              <ToggleButton value="edit" aria-label="Edit markdown mode" sx={{ px: 1.1, py: 0.3, textTransform: 'none', fontSize: '0.74rem', color: '#334155' }}><Edit3 size={13} style={{ marginRight: 4 }} /> Edit</ToggleButton>
            </ToggleButtonGroup>
          )}
          <IconButton size="small" onClick={onClose} disabled={loading || compilingPdf} aria-label="Close report modal" sx={{ color: '#475569', '&:hover': { bgcolor: '#e2e8f0', color: '#0f172a' } }}><X size={18} /></IconButton>
        </Box>
      </DialogTitle>

      <DialogContent sx={{ py: 2, px: 2.5, minHeight: 320, bgcolor: '#ffffff', color: '#0f172a' }}>
        {loading && (
          <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', py: 7, gap: 2 }}>
            <CircularProgress size={32} sx={{ color: '#2563eb' }} />
            <Typography sx={{ color: '#334155', fontSize: '0.9rem', fontWeight: 500 }}>Synthesizing 3–4 page academic report from notebook outputs, figures, and chat history…</Typography>
          </Box>
        )}
        {!loading && (error || compileError) && <Alert severity="error" sx={{ mb: 2 }}>{error || compileError}</Alert>}
        {!loading && reportData && (
          <>
            {!reportData.has_execution_outputs && (
              <Alert severity="warning" sx={{ mb: 2 }}>No executed cell outputs were found yet — run your notebook cells first (Run All) so real metrics and Grad-CAM/plot figures are embedded in the PDF.</Alert>
            )}
            <Box sx={{ display: 'grid', gridTemplateColumns: viewMode === 'split' ? { xs: '1fr', md: '1fr 1fr' } : '1fr', gap: 2 }}>
              {(viewMode === 'edit' || viewMode === 'split') && (
                <textarea
                  aria-label="Edit report markdown"
                  value={editedMarkdown}
                  onChange={(e) => setEditedMarkdown(e.target.value)}
                  style={{ width: '100%', height: '60vh', padding: '14px', borderRadius: 8, border: '1px solid #94a3b8', background: '#ffffff', color: '#0f172a', fontFamily: 'Consolas, Monaco, "Courier New", monospace', fontSize: '0.84rem', lineHeight: 1.55, resize: 'none', outline: 'none' }}
                />
              )}
              {(viewMode === 'preview' || viewMode === 'split') && (
                <Box sx={{ bgcolor: '#f8fafc', color: '#0f172a', border: '1px solid #cbd5e1', borderRadius: 1.5, p: 2.5, height: '60vh', overflowY: 'auto', fontSize: '0.9rem', lineHeight: 1.65, '& h1, & h2, & h3, & h4': { color: '#0f172a', fontWeight: 700, mt: 2, mb: 1 }, '& p, & li': { color: '#1e293b' }, '& code': { bgcolor: '#e2e8f0', color: '#0f172a', px: 0.5, py: 0.15, borderRadius: 0.75, fontSize: '0.84em' }, '& table': { borderCollapse: 'collapse', width: '100%', my: 1.5, bgcolor: '#ffffff' }, '& th, & td': { border: '1px solid #cbd5e1', px: 1.2, py: 0.6, textAlign: 'left', color: '#0f172a' }, '& th': { bgcolor: '#e2e8f0', fontWeight: 700 } }}>
                  <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]} urlTransform={resolveFigureUrl} components={markdownComponents}>
                    {sanitizeMarkdownMath(editedMarkdown)}
                  </ReactMarkdown>
                </Box>
              )}
            </Box>
          </>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 2.5, py: 1.5, bgcolor: '#f8fafc', borderTop: '1px solid #e2e8f0', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
        <Box sx={{ display: 'flex', gap: 1 }}>
          <Button size="small" variant="outlined" onClick={onRegenerate} disabled={loading || compilingPdf || savingReport} sx={outlinedBtnSx}>Regenerate</Button>
          {onSaveReport && (
            <Button
              size="small"
              variant="outlined"
              startIcon={savingReport ? <CircularProgress size={13} /> : savedNotice ? <Check size={14} color="#059669" /> : <Save size={14} />}
              onClick={handleSave}
              disabled={loading || compilingPdf || savingReport || !editedMarkdown.trim() || !isDirty}
              sx={outlinedBtnSx}
            >
              {savingReport ? 'Saving…' : savedNotice ? 'Saved' : 'Save'}
            </Button>
          )}
        </Box>
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <Button size="small" variant="outlined" startIcon={copied ? <Check size={14} color="#059669" /> : <Copy size={14} />} onClick={handleCopy} disabled={loading || !editedMarkdown} sx={outlinedBtnSx}>{copied ? 'Copied' : 'Copy Markdown'}</Button>
          <Button size="small" variant="outlined" startIcon={<FileText size={14} />} onClick={() => triggerDownload(new Blob([editedMarkdown], { type: 'text/markdown;charset=utf-8' }), (reportData?.pdf_filename || 'Assignment_Report.pdf').replace(/\.pdf$/i, '.md'))} disabled={loading || !editedMarkdown} sx={outlinedBtnSx}>Download .md</Button>
          <Button size="small" variant="contained" startIcon={compilingPdf ? <CircularProgress size={14} sx={{ color: '#ffffff' }} /> : <Download size={14} />} onClick={handleDownloadPdf} disabled={loading || compilingPdf || !editedMarkdown} sx={{ textTransform: 'none', bgcolor: '#2563eb', color: '#ffffff', fontWeight: 700, '&:hover': { bgcolor: '#1d4ed8' }, '&.Mui-disabled': { bgcolor: '#cbd5e1', color: '#64748b' } }}>
            {compilingPdf ? 'Compiling PDF…' : isDirty || !reportData?.pdf_base64 ? 'Compile & Download PDF' : 'Download PDF'}
          </Button>
        </Box>
      </DialogActions>
    </Dialog>
  );
}
