import React from 'react';
import { navigateTo } from '../../utils/routing';

/**
 * MUI LinkComponent adapter for LectureScribe's History API router.
 *
 * Renders a native `<a href="...">` so browser right-click ("Open link in new tab",
 * "Copy link address"), middle-click, and Ctrl/Cmd+Click work everywhere.
 * Unmodified left-clicks are intercepted for client-side SPA navigation.
 */
const LinkBehavior = React.forwardRef(function LinkBehavior(
  { href, onClick, target, rel, ...other },
  ref
) {
  const handleClick = (e) => {
    const isModified = e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0;
    const isExternal = target === '_blank' || /^(https?:|mailto:|tel:)/i.test(href || '');

    // Allow native browser handling for modified clicks, middle-click, and external links
    if (isModified || isExternal) {
      return;
    }

    if (href) {
      e.preventDefault();
      if (typeof onClick === 'function') {
        onClick(e);
      } else {
        navigateTo(href);
        if (typeof window !== 'undefined' && typeof PopStateEvent === 'function') {
          window.dispatchEvent(new PopStateEvent('popstate'));
        }
      }
      return;
    }

    if (typeof onClick === 'function') {
      onClick(e);
    }
  };

  return (
    <a
      ref={ref}
      href={href}
      target={target}
      rel={rel}
      onClick={handleClick}
      {...other}
    />
  );
});

export default LinkBehavior;
