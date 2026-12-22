import { useEffect, useState } from 'react';

export function useFullPageWorkspaceHeight(containerRef, isChromeCollapsed, fallbackHeight = 'calc(100vh - 180px)') {
  const [expandedHeight, setExpandedHeight] = useState(fallbackHeight);

  useEffect(() => {
    const measure = () => {
      if (!containerRef?.current || typeof window === 'undefined') return;
      const top = containerRef.current.getBoundingClientRect().top;
      if (Number.isFinite(top) && top >= 0 && window.innerHeight > 0) {
        const available = Math.max(460, Math.floor(window.innerHeight - top));
        setExpandedHeight(`${available}px`);
      }
    };
    let settleTimer = null;
    if (!isChromeCollapsed) {
      settleTimer = setTimeout(measure, 260);
    }
    window.addEventListener('resize', measure);
    return () => {
      if (settleTimer) clearTimeout(settleTimer);
      window.removeEventListener('resize', measure);
    };
  }, [containerRef, isChromeCollapsed]);

  return isChromeCollapsed ? '100vh' : expandedHeight;
}
