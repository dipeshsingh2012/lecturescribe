import React, { useRef } from 'react';
import { Box, Button, Chip, Grid, Paper, Typography } from '@mui/material';
import { FileText, Upload, BookOpen } from 'lucide-react';

const MAX_TOTAL_PDFS = 10;

function mergeUniquePdfs(existing, incoming, remainingSlots) {
  if (remainingSlots <= 0) return existing;
  const seen = new Set(existing.map((f) => `${f.name}:${f.size}`));
  const additions = [];
  for (const file of incoming) {
    if (!file || !file.name?.toLowerCase().endsWith('.pdf')) continue;
    const key = `${file.name}:${file.size}`;
    if (seen.has(key)) continue;
    seen.add(key);
    additions.push(file);
    if (additions.length >= remainingSlots) break;
  }
  return additions.length > 0 ? [...existing, ...additions] : existing;
}

function PdfSlotCard({
  testId,
  inputId,
  title,
  subtitle,
  icon,
  accentColor,
  files,
  onAddFiles,
  onRemoveFile,
  disabled,
  palette
}) {
  const inputRef = useRef(null);

  const handleChange = (e) => {
    const picked = Array.from(e.target.files || []);
    if (picked.length > 0) onAddFiles(picked);
    e.target.value = '';
  };

  return (
    <Paper
      variant="outlined"
      data-testid={testId}
      sx={{
        p: 2,
        borderRadius: 2,
        borderStyle: 'dashed',
        borderColor: files.length > 0 ? accentColor : palette.cardBorder,
        bgcolor: files.length > 0 ? 'rgba(59, 130, 246, 0.03)' : 'transparent',
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        gap: 1.25
      }}
    >
      <Box>
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, mb: 0.5 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
            {icon}
            <Typography variant="subtitle2" sx={{ fontWeight: 700, color: palette.textPrimary }}>
              {title}
            </Typography>
          </Box>
          <input
            id={inputId}
            ref={inputRef}
            type="file"
            accept=".pdf,application/pdf"
            multiple
            style={{ display: 'none' }}
            onChange={handleChange}
          />
          <Button
            size="small"
            variant="outlined"
            disabled={disabled}
            startIcon={<Upload size={13} />}
            onClick={() => inputRef.current?.click()}
            sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.74rem', py: 0.25 }}
          >
            Add PDFs
          </Button>
        </Box>
        <Typography variant="caption" sx={{ color: palette.textSecondary, display: 'block' }}>
          {subtitle}
        </Typography>
      </Box>

      {files.length > 0 && (
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75, mt: 0.5 }}>
          {files.map((file, idx) => (
            <Chip
              key={`${file.name}-${file.size}-${idx}`}
              icon={<FileText size={13} />}
              label={`${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB)`}
              size="small"
              onDelete={disabled ? undefined : () => onRemoveFile(idx)}
              sx={{
                maxWidth: '100%',
                fontWeight: 600,
                fontSize: '0.73rem',
                bgcolor: 'rgba(15, 23, 42, 0.05)'
              }}
            />
          ))}
        </Box>
      )}
    </Paper>
  );
}

export default function StudioPdfUploadSection({
  questionFiles = [],
  sampleFiles = [],
  onQuestionFilesChange,
  onSampleFilesChange,
  disabled = false,
  palette
}) {
  const totalCount = questionFiles.length + sampleFiles.length;
  const remaining = Math.max(0, MAX_TOTAL_PDFS - totalCount);

  return (
    <Box sx={{ mb: 2.5 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
        <Typography variant="caption" sx={{ fontWeight: 700, color: palette.textSecondary }}>
          Attach Assignment &amp; Sample PDFs (Optional — makes Problem Statement optional)
        </Typography>
        <Typography variant="caption" sx={{ color: palette.textSecondary }}>
          {totalCount}/{MAX_TOTAL_PDFS} PDFs
        </Typography>
      </Box>
      <Grid container spacing={1.5}>
        <Grid size={{ xs: 12, md: 6 }}>
          <PdfSlotCard
            testId="studio-question-pdf-slot"
            inputId="studio-question-pdf-input"
            title="Question / Assignment PDFs"
            subtitle="Upload one or more PDFs containing the assignment questions, prompts, or rubric."
            icon={<FileText size={15} color="#2563eb" />}
            accentColor="#3b82f6"
            files={questionFiles}
            disabled={disabled || remaining === 0}
            palette={palette}
            onAddFiles={(picked) => onQuestionFilesChange(mergeUniquePdfs(questionFiles, picked, remaining))}
            onRemoveFile={(idx) => onQuestionFilesChange(questionFiles.filter((_, i) => i !== idx))}
          />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <PdfSlotCard
            testId="studio-sample-pdf-slot"
            inputId="studio-sample-pdf-input"
            title="Sample / Reference PDFs"
            subtitle="Optional exemplars, sample solutions, or format templates to guide structure and style."
            icon={<BookOpen size={15} color="#7e22ce" />}
            accentColor="#9333ea"
            files={sampleFiles}
            disabled={disabled || remaining === 0}
            palette={palette}
            onAddFiles={(picked) => onSampleFilesChange(mergeUniquePdfs(sampleFiles, picked, remaining))}
            onRemoveFile={(idx) => onSampleFilesChange(sampleFiles.filter((_, i) => i !== idx))}
          />
        </Grid>
      </Grid>
    </Box>
  );
}
