import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import RenameDialog from '../RenameDialog';
import SlideOverDrawer from '../SlideOverDrawer';
import ModalShell from '../ModalShell';
import DetailedExplanationAccordion from '../DetailedExplanationAccordion';

describe('Shared UI Primitives', () => {
  it('RenameDialog validates input, renders preview, submits trimmed name, and handles errors', async () => {
    const onClose = vi.fn();
    const onSubmitName = vi.fn().mockRejectedValueOnce(new Error('Duplicate name')).mockResolvedValueOnce();

    render(
      <RenameDialog
        open
        onClose={onClose}
        initialValue="Intro CS"
        title="Rename Item"
        fieldLabel="Item Name"
        onSubmitName={onSubmitName}
        renderPreview={({ trimmed }) => <div data-testid="slug-preview">{trimmed.toLowerCase()}</div>}
      />
    );

    const input = screen.getByLabelText('Item Name');
    const saveBtn = screen.getByRole('button', { name: /Save Changes/i });

    // Unchanged value disables Save
    expect(saveBtn).toBeDisabled();

    // Short value (< 2 chars) disables Save
    fireEvent.change(input, { target: { value: 'A' } });
    expect(saveBtn).toBeDisabled();

    // Valid new name enables Save & renders preview
    fireEvent.change(input, { target: { value: '  Data Structures  ' } });
    expect(screen.getByTestId('slug-preview')).toHaveTextContent('data structures');
    expect(saveBtn).not.toBeDisabled();

    // First submit rejects and shows error alert without closing
    fireEvent.click(saveBtn);
    await waitFor(() => {
      expect(screen.getByText('Duplicate name')).toBeInTheDocument();
    });
    expect(onClose).not.toHaveBeenCalled();

    // Second submit succeeds and closes dialog
    fireEvent.click(saveBtn);
    await waitFor(() => {
      expect(onSubmitName).toHaveBeenLastCalledWith('Data Structures');
      expect(onClose).toHaveBeenCalledTimes(1);
    });
  });

  it('SlideOverDrawer renders title, countBadge, headerActions, and close button', () => {
    const onClose = vi.fn();
    render(
      <SlideOverDrawer
        title="Drawer Title"
        countBadge="3 pending"
        headerActions={<button type="button">Action</button>}
        onClose={onClose}
        closeAriaLabel="Close Drawer"
      >
        <div>Drawer Body</div>
      </SlideOverDrawer>
    );

    expect(screen.getByText('Drawer Title')).toBeInTheDocument();
    expect(screen.getByText('3 pending')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Action' })).toBeInTheDocument();
    expect(screen.getByText('Drawer Body')).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('Close Drawer'));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('ModalShell renders header, body, optional footer, and close action', () => {
    const onClose = vi.fn();
    render(
      <ModalShell
        onClose={onClose}
        headerContent={<span>Header Content</span>}
        footerContent={<span>Footer Content</span>}
      >
        <div>Modal Body</div>
      </ModalShell>
    );

    expect(screen.getByText('Header Content')).toBeInTheDocument();
    expect(screen.getByText('Modal Body')).toBeInTheDocument();
    expect(screen.getByText('Footer Content')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button'));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('DetailedExplanationAccordion handles loading, empty, Ready chip, and markdown explanation states', () => {
    const onToggle = vi.fn();
    const { rerender } = render(
      <DetailedExplanationAccordion
        expanded
        onToggle={onToggle}
        loading
        loadingMessage="Computing proof..."
      />
    );
    expect(screen.getByText('Computing proof...')).toBeInTheDocument();

    rerender(
      <DetailedExplanationAccordion
        expanded
        onToggle={onToggle}
        loading={false}
        explanationText=""
        emptyMessage="Expand to generate"
      />
    );
    expect(screen.getByText('Expand to generate')).toBeInTheDocument();

    rerender(
      <DetailedExplanationAccordion
        expanded
        onToggle={onToggle}
        loading={false}
        explanationText="See derivation at [01:30]."
        responseTimeMs={420}
      />
    );
    expect(screen.getByText('Ready')).toBeInTheDocument();
    expect(screen.getByText(/See derivation at/i)).toBeInTheDocument();
  });
});
