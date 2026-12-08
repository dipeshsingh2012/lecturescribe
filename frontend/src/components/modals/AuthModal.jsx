import React, { useState, useEffect } from 'react';
import {
  Dialog,
  DialogTitle,
  DialogContent,
  Box,
  Tabs,
  Tab,
  TextField,
  Button,
  Typography,
  Alert,
  Divider,
  IconButton,
  InputAdornment,
  CircularProgress
} from '@mui/material';
import { X, Eye, EyeOff, KeyRound, UserCheck } from 'lucide-react';
import GoogleIcon from '../common/GoogleIcon';

/**
 * Username/Email + Password authentication modal supporting:
 *  - 'login': Sign in with username or email + password
 *  - 'register': Create account or link a password to an existing Google email
 *  - 'set-password': Set or update password while signed in (for college/offline login)
 */
export default function AuthModal({
  open = false,
  mode = 'login',
  onClose,
  googleUser = null,
  onLogin,
  onRegister,
  onSetPassword,
  onGoogleSignIn
}) {
  const [activeTab, setActiveTab] = useState(mode === 'register' ? 'register' : 'login');
  const [identifier, setIdentifier] = useState('');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [successMsg, setSuccessMsg] = useState('');

  const isSetPasswordMode = mode === 'set-password';

  useEffect(() => {
    if (open) {
      setActiveTab(mode === 'register' ? 'register' : 'login');
      setErrorMsg('');
      setSuccessMsg('');
      setPassword('');
      setConfirmPassword('');
      setCurrentPassword('');
      if (isSetPasswordMode && googleUser) {
        setEmail(googleUser.email || '');
        setUsername(googleUser.username || '');
      }
    }
  }, [open, mode, isSetPasswordMode, googleUser]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setSuccessMsg('');

    if (isSetPasswordMode) {
      if (password.length < 8) {
        setErrorMsg('New password must be at least 8 characters long.');
        return;
      }
      if (password !== confirmPassword) {
        setErrorMsg('Passwords do not match.');
        return;
      }
      setIsSubmitting(true);
      try {
        await onSetPassword({
          email: googleUser?.email || email,
          username: username.trim() || undefined,
          newPassword: password,
          currentPassword: currentPassword || undefined
        });
        setSuccessMsg('Password saved! You can now sign in with your username/email and password on any network.');
        setPassword('');
        setConfirmPassword('');
        setCurrentPassword('');
      } catch (err) {
        setErrorMsg(err.message || 'Could not update password.');
      } finally {
        setIsSubmitting(false);
      }
      return;
    }

    if (activeTab === 'login') {
      if (!identifier.trim() || !password) {
        setErrorMsg('Please enter your username/email and password.');
        return;
      }
      setIsSubmitting(true);
      try {
        await onLogin(identifier.trim(), password);
        onClose?.();
      } catch (err) {
        setErrorMsg(err.message || 'Invalid username/email or password.');
      } finally {
        setIsSubmitting(false);
      }
      return;
    }

    // Register / link existing Google email
    if (!username.trim() || !email.trim() || !password) {
      setErrorMsg('Username, email, and password are required.');
      return;
    }
    if (password.length < 8) {
      setErrorMsg('Password must be at least 8 characters long.');
      return;
    }
    if (password !== confirmPassword) {
      setErrorMsg('Passwords do not match.');
      return;
    }
    setIsSubmitting(true);
    try {
      await onRegister({
        username: username.trim(),
        email: email.trim(),
        password,
        name: displayName.trim() || undefined
      });
      onClose?.();
    } catch (err) {
      setErrorMsg(err.message || 'Could not create account.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={isSubmitting ? undefined : onClose}
      maxWidth="xs"
      fullWidth
      slotProps={{
        paper: {
          sx: {
            borderRadius: 3,
            bgcolor: 'var(--card-bg)',
            color: 'var(--text-primary)',
            border: '1px solid var(--border-color)'
          }
        }
      }}
    >
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', pb: 1 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          {isSetPasswordMode ? <KeyRound size={20} color="#7c3aed" /> : <UserCheck size={20} color="#7c3aed" />}
          <Typography variant="h6" sx={{ fontWeight: 800, fontSize: '1.05rem' }}>
            {isSetPasswordMode ? 'Set / Update Login Password' : 'LectureScribe Account'}
          </Typography>
        </Box>
        <IconButton size="small" aria-label="Close sign in dialog" onClick={onClose} disabled={isSubmitting}>
          <X size={18} />
        </IconButton>
      </DialogTitle>

      <DialogContent sx={{ pt: 1 }}>
        {!isSetPasswordMode && (
          <Tabs
            value={activeTab}
            onChange={(_, val) => {
              setActiveTab(val);
              setErrorMsg('');
              setSuccessMsg('');
            }}
            variant="fullWidth"
            sx={{ mb: 2, borderBottom: '1px solid var(--border-color)' }}
          >
            <Tab label="Sign In" value="login" sx={{ textTransform: 'none', fontWeight: 700 }} />
            <Tab label="Create Account" value="register" sx={{ textTransform: 'none', fontWeight: 700 }} />
          </Tabs>
        )}

        {errorMsg && (
          <Alert severity="error" sx={{ mb: 2, borderRadius: 2, fontSize: '0.82rem' }}>
            {errorMsg}
          </Alert>
        )}
        {successMsg && (
          <Alert severity="success" sx={{ mb: 2, borderRadius: 2, fontSize: '0.82rem' }}>
            {successMsg}
          </Alert>
        )}

        <Box component="form" onSubmit={handleSubmit} sx={{ display: 'flex', flexDirection: 'column', gap: 1.75 }}>
          {isSetPasswordMode ? (
            <>
              <Typography variant="caption" sx={{ color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                Set a username and password for <strong>{googleUser?.email}</strong> so you can sign in on college or restricted networks where Google Sign-In is blocked.
              </Typography>
              <TextField
                label="Username (optional)"
                size="small"
                fullWidth
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. dipesh"
                autoComplete="username"
              />
              {googleUser?.has_password && (
                <TextField
                  label="Current Password"
                  type={showPassword ? 'text' : 'password'}
                  size="small"
                  fullWidth
                  required
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  autoComplete="current-password"
                />
              )}
              <TextField
                label="New Password (min 8 chars)"
                type={showPassword ? 'text' : 'password'}
                size="small"
                fullWidth
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="new-password"
                slotProps={{
                  input: {
                    endAdornment: (
                      <InputAdornment position="end">
                        <IconButton size="small" onClick={() => setShowPassword((p) => !p)} aria-label="Toggle password visibility">
                          {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                        </IconButton>
                      </InputAdornment>
                    )
                  }
                }}
              />
              <TextField
                label="Confirm New Password"
                type={showPassword ? 'text' : 'password'}
                size="small"
                fullWidth
                required
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                autoComplete="new-password"
              />
            </>
          ) : activeTab === 'login' ? (
            <>
              <TextField
                label="Username or Email"
                size="small"
                fullWidth
                required
                autoFocus
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="username or you@example.com"
                autoComplete="username"
              />
              <TextField
                label="Password"
                type={showPassword ? 'text' : 'password'}
                size="small"
                fullWidth
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                slotProps={{
                  input: {
                    endAdornment: (
                      <InputAdornment position="end">
                        <IconButton size="small" onClick={() => setShowPassword((p) => !p)} aria-label="Toggle password visibility">
                          {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                        </IconButton>
                      </InputAdornment>
                    )
                  }
                }}
              />
            </>
          ) : (
            <>
              <Typography variant="caption" sx={{ color: 'var(--text-secondary)', lineHeight: 1.4 }}>
                Tip: Using the same email you used with Google Sign-In links your existing courses, progress, and quizzes automatically.
              </Typography>
              <TextField
                label="Username"
                size="small"
                fullWidth
                required
                autoFocus
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. dipesh"
                autoComplete="username"
              />
              <TextField
                label="Email"
                type="email"
                size="small"
                fullWidth
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                autoComplete="email"
              />
              <TextField
                label="Display Name (optional)"
                size="small"
                fullWidth
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="Your name"
                autoComplete="name"
              />
              <TextField
                label="Password (min 8 chars)"
                type={showPassword ? 'text' : 'password'}
                size="small"
                fullWidth
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="new-password"
                slotProps={{
                  input: {
                    endAdornment: (
                      <InputAdornment position="end">
                        <IconButton size="small" onClick={() => setShowPassword((p) => !p)} aria-label="Toggle password visibility">
                          {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                        </IconButton>
                      </InputAdornment>
                    )
                  }
                }}
              />
              <TextField
                label="Confirm Password"
                type={showPassword ? 'text' : 'password'}
                size="small"
                fullWidth
                required
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                autoComplete="new-password"
              />
            </>
          )}

          <Button
            type="submit"
            variant="contained"
            fullWidth
            disabled={isSubmitting}
            sx={{
              mt: 0.5,
              py: 1,
              borderRadius: 2,
              textTransform: 'none',
              fontWeight: 700,
              bgcolor: '#7c3aed',
              '&:hover': { bgcolor: '#6d28d9' }
            }}
          >
            {isSubmitting ? (
              <CircularProgress size={18} color="inherit" />
            ) : isSetPasswordMode ? (
              'Save Password'
            ) : activeTab === 'login' ? (
              'Sign In'
            ) : (
              'Create Account'
            )}
          </Button>
        </Box>

        {!isSetPasswordMode && typeof onGoogleSignIn === 'function' && (
          <>
            <Divider sx={{ my: 2 }}>
              <Typography variant="caption" sx={{ color: 'var(--text-secondary)' }}>or</Typography>
            </Divider>
            <Button
              variant="outlined"
              fullWidth
              startIcon={<GoogleIcon />}
              onClick={() => {
                onClose?.();
                onGoogleSignIn(false);
              }}
              sx={{
                py: 0.9,
                borderRadius: 2,
                textTransform: 'none',
                fontWeight: 600,
                borderColor: 'var(--border-color)',
                color: 'var(--text-primary)'
              }}
            >
              Continue with Google
            </Button>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
