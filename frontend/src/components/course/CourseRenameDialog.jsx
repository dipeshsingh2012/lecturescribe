import React from 'react';
import { Box, Typography } from '@mui/material';
import { Globe } from 'lucide-react';
import { normalizeCourseSlug } from '../../utils/routing';
import RenameDialog from '../common/RenameDialog';

export default function CourseRenameDialog({
  open,
  onClose,
  course,
  onRename,
  currentTheme
}) {
  const currentName = typeof course === 'string' ? course : (course?.course_name || '');
  const courseIdentifier = typeof course === 'string' ? course : (course?.course_slug || course?.course_name || '');

  return (
    <RenameDialog
      open={open}
      onClose={onClose}
      initialValue={currentName}
      title="Edit Course Name"
      description="Renaming this course will update all associated lectures, notes, quizzes, and resources while preserving existing streaming links."
      fieldLabel="Course Name"
      defaultErrorMessage="Failed to rename course. Please try again."
      onSubmitName={async (trimmed) => {
        if (typeof onRename === 'function') {
          await onRename(courseIdentifier, trimmed);
        }
      }}
      renderPreview={({ trimmed }) => {
        const previewSlug = normalizeCourseSlug(trimmed) || 'course-name';
        return (
          <Box
            sx={{
              mt: 2,
              p: 1.5,
              borderRadius: 2,
              bgcolor: 'var(--highlight-bg)',
              border: '1px solid var(--badge-border)',
              display: 'flex',
              alignItems: 'center',
              gap: 1
            }}
          >
            <Globe size={16} color={currentTheme?.palette?.textSecondary || '#6b7280'} />
            <Typography variant="caption" sx={{ color: currentTheme?.palette?.textSecondary || 'text.secondary', fontFamily: 'monospace' }}>
              URL Path: <strong>/course/{previewSlug}</strong>
            </Typography>
          </Box>
        );
      }}
      currentTheme={currentTheme}
    />
  );
}
