import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import AuthModal from '../AuthModal';

describe('AuthModal component', () => {
  it('submits username/email and password in Sign In mode', async () => {
    const onLogin = vi.fn().mockResolvedValue({ email: 'dipesh@college.edu' });
    const onClose = vi.fn();

    render(
      <AuthModal
        open={true}
        mode="login"
        onClose={onClose}
        onLogin={onLogin}
        onRegister={vi.fn()}
        onSetPassword={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText(/Username or Email/i), { target: { value: 'dipesh' } });
    fireEvent.change(screen.getByLabelText(/^Password/i), { target: { value: 'SecurePassword123' } });
    fireEvent.click(screen.getByRole('button', { name: /^Sign In$/i }));

    await waitFor(() => {
      expect(onLogin).toHaveBeenCalledWith('dipesh', 'SecurePassword123');
      expect(onClose).toHaveBeenCalled();
    });
  });

  it('switches to Create Account tab, validates matching passwords, and registers', async () => {
    const onRegister = vi.fn().mockResolvedValue({ email: 'dipesh@college.edu' });
    const onClose = vi.fn();

    render(
      <AuthModal
        open={true}
        mode="login"
        onClose={onClose}
        onLogin={vi.fn()}
        onRegister={onRegister}
        onSetPassword={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('tab', { name: /Create Account/i }));
    fireEvent.change(screen.getByLabelText(/^Username/i), { target: { value: 'dipesh' } });
    fireEvent.change(screen.getByLabelText(/^Email/i), { target: { value: 'dipesh@college.edu' } });
    fireEvent.change(screen.getByLabelText(/^Password \(min 8 chars\)/i), { target: { value: 'SecurePass123' } });
    fireEvent.change(screen.getByLabelText(/^Confirm Password/i), { target: { value: 'Mismatch123' } });
    fireEvent.click(screen.getByRole('button', { name: /^Create Account$/i }));

    expect(await screen.findByText(/Passwords do not match/i)).toBeInTheDocument();
    expect(onRegister).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/^Confirm Password/i), { target: { value: 'SecurePass123' } });
    fireEvent.click(screen.getByRole('button', { name: /^Create Account$/i }));

    await waitFor(() => {
      expect(onRegister).toHaveBeenCalledWith({
        username: 'dipesh',
        email: 'dipesh@college.edu',
        password: 'SecurePass123',
        name: undefined
      });
      expect(onClose).toHaveBeenCalled();
    });
  });
});
