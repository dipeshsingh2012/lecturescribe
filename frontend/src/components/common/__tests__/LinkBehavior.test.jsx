import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ThemeProvider } from '@mui/material/styles';
import { Button, IconButton, Link } from '@mui/material';
import LinkBehavior from '../LinkBehavior';
import { createAppMuiTheme, LMS_THEMES } from '../../../store/themeStore';

describe('LinkBehavior (MUI LinkComponent)', () => {
  const muiTheme = createAppMuiTheme(LMS_THEMES.academic);

  it('renders MUI Button, IconButton, and Link as native anchors with href', () => {
    render(
      <ThemeProvider theme={muiTheme}>
        <Button href="/calendar">Calendar</Button>
        <IconButton href="/course/cs229" aria-label="Course Link">Go</IconButton>
        <Link href="/llm-audit">Audit</Link>
      </ThemeProvider>
    );

    expect(screen.getByRole('link', { name: 'Calendar' })).toHaveAttribute('href', '/calendar');
    expect(screen.getByRole('link', { name: 'Course Link' })).toHaveAttribute('href', '/course/cs229');
    expect(screen.getByRole('link', { name: 'Audit' })).toHaveAttribute('href', '/llm-audit');
  });

  it('intercepts unmodified left-click for SPA navigation but allows Ctrl/Cmd+Click and middle-click', () => {
    const onClick = vi.fn();
    render(
      <Link component={LinkBehavior} href="/course/cs229" onClick={onClick}>
        CS229
      </Link>
    );
    const anchor = screen.getByRole('link', { name: 'CS229' });

    // Unmodified left-click invokes SPA handler and prevents default reload
    const normalClick = fireEvent.click(anchor, { button: 0 });
    expect(normalClick).toBe(false); // preventDefault called
    expect(onClick).toHaveBeenCalledTimes(1);

    // Ctrl+Click / Cmd+Click lets browser open in a new tab natively without calling SPA handler
    const ctrlClick = fireEvent.click(anchor, { button: 0, ctrlKey: true });
    expect(ctrlClick).toBe(true); // not prevented
    expect(onClick).toHaveBeenCalledTimes(1);

    const metaClick = fireEvent.click(anchor, { button: 0, metaKey: true });
    expect(metaClick).toBe(true);
    expect(onClick).toHaveBeenCalledTimes(1);

    // Middle-click (button: 1) lets browser open in a new tab natively
    const middleClick = fireEvent.click(anchor, { button: 1 });
    expect(middleClick).toBe(true);
    expect(onClick).toHaveBeenCalledTimes(1);
  });
});
