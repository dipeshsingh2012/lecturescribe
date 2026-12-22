import React, { useRef, useState } from 'react';
import {
  Box,
  Button,
  CircularProgress,
  IconButton,
  Paper,
  Tooltip,
  Typography
} from '@mui/material';
import { Download, Eye, Trash2, Upload } from 'lucide-react';
import { getAuthHeaders } from '../../utils/authHeaders';
import { downloadWorkspaceFile } from '../../hooks/useWorkspaceFilePreview';
import WorkspaceFileViewerModal from './WorkspaceFileViewerModal';

export default function StudioWorkspaceFilesBar({
  open,
  baseStudioUrl,
  files = [],
  onFilesChange,
  onError,
  palette
}) {
  const fileInputRef = useRef(null);
  const [uploading, setUploading] = useState(false);
  const [previewFilename, setPreviewFilename] = useState(null);

  const handleUpload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !baseStudioUrl) return;
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append('file', file);
      const res = await fetch(`${baseStudioUrl}/files`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: formData
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `File upload failed (${res.status})`);
      }
      const data = await res.json();
      if (Array.isArray(data.files)) onFilesChange(data.files);
    } catch (err) {
      onError?.(err.message || 'Failed to upload workspace file.');
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (filename) => {
    if (!baseStudioUrl || !filename) return;
    try {
      const res = await fetch(`${baseStudioUrl}/files/${encodeURIComponent(filename)}`, {
        method: 'DELETE',
        headers: getAuthHeaders()
      });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data.files)) onFilesChange(data.files);
      }
    } catch (err) {
      onError?.(err.message || 'Failed to delete workspace file.');
    }
  };

  return (
    <>
      {open && (
        <Paper
          elevation={0}
          data-testid="studio-files-drawer"
          sx={{
            px: 3,
            py: 1.5,
            borderBottom: `1px solid ${palette.cardBorder}`,
            bgcolor: '#f8fafc'
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
            <Typography variant="caption" sx={{ fontWeight: 800, color: palette.textPrimary }}>
              SESSION WORKSPACE FILES (Grounded in Co-Pilot &amp; Draft Generation)
            </Typography>
            <Box>
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,.docx,.pptx,.md,.txt,.csv,.xlsx"
                style={{ display: 'none' }}
                onChange={handleUpload}
              />
              <Button
                size="small"
                variant="contained"
                disabled={uploading}
                startIcon={uploading ? <CircularProgress size={12} color="inherit" /> : <Upload size={12} />}
                onClick={() => fileInputRef.current?.click()}
                sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.73rem', py: 0.25 }}
              >
                {uploading ? 'Uploading...' : 'Upload File'}
              </Button>
            </Box>
          </Box>
          {files.length === 0 ? (
            <Typography variant="caption" sx={{ color: palette.textSecondary }}>
              No files uploaded yet. Upload question PDFs, sample PDFs, or reference notes to ground the Co-Pilot.
            </Typography>
          ) : (
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
              {files.map((f) => (
                <Box
                  key={f.filename}
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 0.75,
                    px: 1.25,
                    py: 0.5,
                    bgcolor: '#ffffff',
                    borderRadius: 1.5,
                    border: '1px solid #e2e8f0'
                  }}
                >
                  <Typography
                    variant="caption"
                    onClick={() => baseStudioUrl && setPreviewFilename(f.filename)}
                    sx={{
                      fontWeight: 700,
                      color: '#0f172a',
                      cursor: baseStudioUrl ? 'pointer' : 'default',
                      '&:hover': baseStudioUrl ? { color: '#2563eb', textDecoration: 'underline' } : {}
                    }}
                  >
                    {f.filename}{' '}
                    <span style={{ color: '#64748b', fontWeight: 500 }}>
                      ({Math.max(1, Math.round((f.size_bytes || 0) / 1024))} KB)
                    </span>
                  </Typography>
                  <Tooltip title="Preview file">
                    <IconButton
                      size="small"
                      aria-label={`View ${f.filename}`}
                      onClick={() => setPreviewFilename(f.filename)}
                      sx={{ p: 0.35, color: '#2563eb' }}
                    >
                      <Eye size={13} />
                    </IconButton>
                  </Tooltip>
                  <Tooltip title="Download file">
                    <IconButton
                      size="small"
                      aria-label={`Download ${f.filename}`}
                      onClick={() => downloadWorkspaceFile(baseStudioUrl, f.filename)}
                      sx={{ p: 0.35, color: '#475569' }}
                    >
                      <Download size={13} />
                    </IconButton>
                  </Tooltip>
                  <Tooltip title="Remove file">
                    <IconButton
                      size="small"
                      aria-label={`Delete ${f.filename}`}
                      onClick={() => handleDelete(f.filename)}
                      sx={{ p: 0.35, color: '#dc2626' }}
                    >
                      <Trash2 size={13} />
                    </IconButton>
                  </Tooltip>
                </Box>
              ))}
            </Box>
          )}
        </Paper>
      )}
      <WorkspaceFileViewerModal
        open={Boolean(previewFilename)}
        filename={previewFilename}
        baseStudioUrl={baseStudioUrl}
        onClose={() => setPreviewFilename(null)}
      />
    </>
  );
}
