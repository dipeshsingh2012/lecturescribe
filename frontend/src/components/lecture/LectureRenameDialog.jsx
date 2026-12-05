import React from 'react';
import RenameDialog from '../common/RenameDialog';

export default function LectureRenameDialog({
  open,
  onClose,
  lecture,
  onRename,
  currentTheme
}) {
  const currentTitle = typeof lecture === 'string'
    ? lecture
    : (lecture?.video_title || lecture?.title || '');
  const videoId = typeof lecture === 'object'
    ? (lecture?.video_id || lecture?.videoId || lecture?.id || '')
    : '';

  return (
    <RenameDialog
      open={open}
      onClose={onClose}
      initialValue={currentTitle}
      title="Edit Lecture Title"
      description="Updating this lecture title will update your course workspace, transcripts, and study notes."
      fieldLabel="Lecture Title"
      tooShortText="Title must be at least 2 characters long"
      helperTextFormatter={({ trimmed, maxLength }) => `${trimmed.length} / ${maxLength}`}
      defaultErrorMessage="Failed to rename lecture. Please try again."
      onSubmitName={async (trimmed) => {
        if (typeof onRename === 'function') {
          await onRename(videoId, trimmed);
        }
      }}
      currentTheme={currentTheme}
      useOutlinedThemeStyles
      actionsPb={2}
    />
  );
}
