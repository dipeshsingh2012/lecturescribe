import { useState } from 'react';

/**
 * Shared inline resource-renaming state and handlers used by CourseLibrary and LectureResourcesShelf.
 */
export default function useResourceRename(handleRenameResource) {
  const [editingResourceId, setEditingResourceId] = useState(null);
  const [renameTitleInput, setRenameTitleInput] = useState('');
  const [isRenaming, setIsRenaming] = useState(false);

  const startRenaming = (res) => {
    setEditingResourceId(res.id);
    setRenameTitleInput(res.title || res.filename || '');
  };

  const cancelRenaming = () => {
    setEditingResourceId(null);
    setRenameTitleInput('');
  };

  const saveRename = async (resId) => {
    if (!renameTitleInput.trim() || !handleRenameResource) {
      cancelRenaming();
      return;
    }
    setIsRenaming(true);
    try {
      await handleRenameResource(resId, renameTitleInput.trim());
      setEditingResourceId(null);
    } finally {
      setIsRenaming(false);
    }
  };

  return {
    editingResourceId,
    renameTitleInput,
    setRenameTitleInput,
    isRenaming,
    startRenaming,
    cancelRenaming,
    saveRename
  };
}
