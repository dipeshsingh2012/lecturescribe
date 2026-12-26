import { createTheme } from '@mui/material/styles';
import LinkBehavior from '../components/common/LinkBehavior';

/**
 * Scoped high-contrast dark MUI theme for the Google Colab-style Notebook Workspace
 * and all nested notebook modals/drawers/menus. Prevents light-mode MUI defaults
 * (e.g. rgba(0,0,0,0.26) disabled text) from disappearing against #131314/#181a1b surfaces.
 */
export const notebookDarkTheme = createTheme({
  palette: {
    mode: 'dark',
    primary: {
      main: '#8ab4f8',
      dark: '#669df6',
      contrastText: '#0f172a',
    },
    secondary: {
      main: '#81c995',
      contrastText: '#0f172a',
    },
    error: {
      main: '#f28b82',
      dark: '#dc2626',
      contrastText: '#ffffff',
    },
    background: {
      default: '#131314',
      paper: '#1e2024',
    },
    text: {
      primary: '#e8eaed',
      secondary: '#bdc1c6',
      disabled: 'rgba(232, 234, 237, 0.62)',
    },
    divider: '#3c4043',
    action: {
      active: '#e8eaed',
      hover: 'rgba(232, 234, 237, 0.1)',
      selected: 'rgba(138, 180, 248, 0.2)',
      disabled: 'rgba(232, 234, 237, 0.62)',
      disabledBackground: 'rgba(255, 255, 255, 0.14)',
      focus: 'rgba(138, 180, 248, 0.24)',
    },
  },
  shape: { borderRadius: 8 },
  typography: {
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif',
  },
  components: {
    MuiLink: {
      defaultProps: {
        component: LinkBehavior,
      },
    },
    MuiButtonBase: {
      defaultProps: {
        LinkComponent: LinkBehavior,
      },
    },
    MuiButton: {
      styleOverrides: {
        root: {
          '&:focus-visible': {
            outline: '2px solid #8ab4f8',
            outlineOffset: '2px',
          },
          '&.Mui-disabled': {
            color: 'rgba(232, 234, 237, 0.68)',
          },
        },
        contained: {
          color: '#ffffff',
          '&.Mui-disabled': {
            color: 'rgba(255, 255, 255, 0.8)',
            backgroundColor: 'rgba(138, 180, 248, 0.28)',
          },
        },
        outlined: {
          color: '#e8eaed',
          borderColor: '#5f6368',
          '&:hover': {
            borderColor: '#9aa0a6',
            backgroundColor: 'rgba(232, 234, 237, 0.08)',
          },
          '&.Mui-disabled': {
            color: 'rgba(232, 234, 237, 0.64)',
            borderColor: 'rgba(232, 234, 237, 0.28)',
            backgroundColor: 'rgba(255, 255, 255, 0.05)',
          },
        },
        text: {
          '&.Mui-disabled': {
            color: 'rgba(232, 234, 237, 0.58)',
          },
        },
      },
    },
    MuiIconButton: {
      styleOverrides: {
        root: {
          '&:focus-visible': {
            outline: '2px solid #8ab4f8',
            outlineOffset: '2px',
          },
          '&.Mui-disabled': {
            color: 'rgba(232, 234, 237, 0.45)',
          },
        },
      },
    },
  },
});

export default notebookDarkTheme;
