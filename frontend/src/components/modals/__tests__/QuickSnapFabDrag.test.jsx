import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import QuickSnapModal from '../QuickSnapModal';

describe('QuickSnapModal movable FAB', () => {
  beforeEach(() => {
    window.localStorage.clear();
    Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 1280 });
    Object.defineProperty(window, 'innerHeight', { writable: true, configurable: true, value: 800 });
  });

  it('opens the modal on a normal click without dragging', () => {
    render(<QuickSnapModal userEmail="student@example.com" />);
    const fab = screen.getByRole('button', { name: /Quick Snap & Solve/i });
    fireEvent.click(fab);
    expect(screen.queryByRole('button', { name: /Quick Snap & Solve/i })).toBeNull();
  });

  it('drags to a new position, persists to localStorage, and does not open modal on drop', () => {
    render(<QuickSnapModal userEmail="student@example.com" />);
    const fab = screen.getByRole('button', { name: /Quick Snap & Solve/i });

    vi.spyOn(fab, 'getBoundingClientRect').mockReturnValue({
      left: 1200,
      top: 720,
      right: 1244,
      bottom: 764,
      width: 44,
      height: 44,
      x: 1200,
      y: 720,
      toJSON: () => ({}),
    });

    fireEvent.pointerDown(fab, { pointerId: 1, pointerType: 'mouse', button: 0, clientX: 1220, clientY: 740 });
    fireEvent.pointerMove(window, { pointerId: 1, clientX: 900, clientY: 500 });
    fireEvent.pointerUp(window, { pointerId: 1, clientX: 900, clientY: 500 });
    // Browsers fire click after pointerup; verify it is suppressed
    fireEvent.click(fab);

    const fabAfter = screen.getByRole('button', { name: /Quick Snap & Solve/i });
    expect(fabAfter.style.left).toBe('880px');
    expect(fabAfter.style.top).toBe('480px');

    const saved = JSON.parse(window.localStorage.getItem('lecturescribe_quick_solver_fab_pos'));
    expect(saved).toEqual({ x: 880, y: 480 });
  });

  it('restores saved position from localStorage clamped within the viewport', () => {
    window.localStorage.setItem(
      'lecturescribe_quick_solver_fab_pos',
      JSON.stringify({ x: 5000, y: -50 })
    );
    render(<QuickSnapModal userEmail="student@example.com" />);
    const fab = screen.getByRole('button', { name: /Quick Snap & Solve/i });
    // Clamped to [8, 1280 - 44 - 8 = 1228] and [8, 800 - 44 - 8 = 748]
    expect(fab.style.left).toBe('1228px');
    expect(fab.style.top).toBe('8px');
  });
});
