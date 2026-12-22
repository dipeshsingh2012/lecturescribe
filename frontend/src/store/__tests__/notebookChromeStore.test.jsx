import React from 'react';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { useNotebookChromeStore, isNotebookUrlActive } from '../notebookChromeStore';
import LectureScribeNotebook from '../../components/course/LectureScribeNotebook';

describe('notebookChromeStore & LectureScribeNotebook header collapse', () => {
  beforeEach(() => {
    useNotebookChromeStore.getState().resetChrome();
    window.history.replaceState({}, '', '/course/ml-101?tab=assignments');
  });

  it('detects direct notebook URLs accurately via isNotebookUrlActive', () => {
    expect(isNotebookUrlActive()).toBe(false);

    window.history.replaceState({}, '', '/course/ml-101?tab=assignments&notebook=nb_42');
    expect(isNotebookUrlActive()).toBe(true);

    window.history.replaceState({}, '', '/course/ml-101?tab=assignments&studio=new');
    expect(isNotebookUrlActive()).toBe(true);

    window.history.replaceState({}, '', '/course/ml-101?tab=assignments&studio=asgn_studio_99');
    expect(isNotebookUrlActive()).toBe(true);

    window.history.replaceState({}, '', '/course/ml-101?tab=assignments&notebook=');
    expect(isNotebookUrlActive()).toBe(false);

    window.history.replaceState({}, '', '/course/ml-101?tab=lectures&notebook=nb_42');
    expect(isNotebookUrlActive()).toBe(false);

    window.history.replaceState({}, '', '/course/ml-101?tab=lectures&studio=asgn_studio_99');
    expect(isNotebookUrlActive()).toBe(false);
  });

  it('toggles notebook headers and outer chrome independently and restores on exit', () => {
    const store = useNotebookChromeStore;
    store.getState().enterNotebookMode();
    expect(store.getState()).toMatchObject({
      isNotebookActive: true,
      isOuterChromeCollapsed: true,
      isNotebookHeaderCollapsed: true
    });

    store.getState().toggleNotebookHeader();
    expect(store.getState().isNotebookHeaderCollapsed).toBe(false);
    expect(store.getState().isOuterChromeCollapsed).toBe(true);

    store.getState().toggleOuterChrome();
    expect(store.getState().isOuterChromeCollapsed).toBe(false);

    store.getState().exitNotebookMode();
    expect(store.getState()).toMatchObject({
      isNotebookActive: false,
      isOuterChromeCollapsed: false,
      isNotebookHeaderCollapsed: true
    });
  });

  it('collapses all headers on LectureScribeNotebook mount, supports rail toggles, and restores on unmount', () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        status: 'success',
        session_id: 'nb_collapse_test',
        title: 'Headerless_Test.ipynb',
        notebook_json: {
          nbformat: 4,
          nbformat_minor: 5,
          metadata: {},
          cells: [{ cell_type: 'code', source: ['print(1)'], metadata: {}, outputs: [], execution_count: null }]
        },
        chat_history: [],
        files: []
      })
    });

    const onClose = vi.fn();
    const { unmount } = render(
      <LectureScribeNotebook
        courseName="Data Science Lab"
        initialSessionId="nb_collapse_test"
        onClose={onClose}
        userEmail="student@example.com"
        userName="Dipesh"
      />
    );

    // Immediately on mount, both outer chrome and internal notebook headers are collapsed
    expect(useNotebookChromeStore.getState()).toMatchObject({
      isNotebookActive: true,
      isOuterChromeCollapsed: true,
      isNotebookHeaderCollapsed: true
    });
    const headerWrapper = screen.getByTestId('notebook-header-collapse');
    expect(headerWrapper).toHaveStyle({ maxHeight: '0px', opacity: '0' });

    // Rail toggle expands the internal notebook headers while keeping outer chrome collapsed
    fireEvent.click(screen.getByRole('button', { name: /Show notebook headers/i }));
    expect(useNotebookChromeStore.getState().isNotebookHeaderCollapsed).toBe(false);
    expect(useNotebookChromeStore.getState().isOuterChromeCollapsed).toBe(true);
    expect(headerWrapper).toHaveStyle({ opacity: '1' });

    // Outer chrome toggle inside Row 1 expands outer chrome
    fireEvent.click(screen.getByRole('button', { name: /Show navigation header/i }));
    expect(useNotebookChromeStore.getState().isOuterChromeCollapsed).toBe(false);

    // Rail Back button closes notebook
    fireEvent.click(screen.getByRole('button', { name: /Rail Back to Assignments/i }));
    expect(onClose).toHaveBeenCalledTimes(1);

    // Unmounting restores outer chrome for the rest of the app
    unmount();
    expect(useNotebookChromeStore.getState()).toMatchObject({
      isNotebookActive: false,
      isOuterChromeCollapsed: false
    });
  });
});
