import { useEffect, useRef } from 'react';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

function isElementVisibleAndEnabled(element: HTMLElement): boolean {
  if (element.hasAttribute('disabled')) {
    return false;
  }

  if (element.closest('[hidden], [inert], [aria-hidden="true"]')) {
    return false;
  }

  const style = window.getComputedStyle(element);
  if (style.display === 'none' || style.visibility === 'hidden') {
    return false;
  }

  return true;
}

export function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(
    container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
  ).filter(isElementVisibleAndEnabled);
}

/**
 * Traps keyboard Tab navigation inside an active dialog element, supports Escape
 * dismissal, prevents focus from leaving the dialog, and restores focus to the
 * previous element when closed.
 */
export function useFocusTrap(
  isOpen: boolean,
  onEscape?: () => void,
): React.RefObject<HTMLDivElement> {
  const containerRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const onEscapeRef = useRef(onEscape);

  onEscapeRef.current = onEscape;

  useEffect(() => {
    if (!isOpen) {
      return;
    }

    previousFocusRef.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    const container = containerRef.current;
    if (!container) {
      return;
    }

    const focusInitialElement = () => {
      const active = document.activeElement;
      if (active instanceof HTMLElement && container.contains(active)) {
        return;
      }

      const focusables = getFocusableElements(container);
      if (focusables.length > 0) {
        focusables[0].focus();
      } else {
        container.focus();
      }
    };

    // Focus synchronously on open so user/test focus calls are never overwritten
    // by a delayed animation-frame callback.
    focusInitialElement();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        onEscapeRef.current?.();
        return;
      }

      if (event.key !== 'Tab') {
        return;
      }

      const focusables = getFocusableElements(container);
      if (focusables.length === 0) {
        event.preventDefault();
        container.focus();
        return;
      }

      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;

      if (
        !(active instanceof HTMLElement) ||
        !container.contains(active) ||
        active === container ||
        !focusables.includes(active)
      ) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
        return;
      }

      if (event.shiftKey && active === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && active === last) {
        event.preventDefault();
        first.focus();
      }
    };

    const handleFocusIn = (event: FocusEvent) => {
      const target = event.target;
      if (target instanceof HTMLElement && !container.contains(target)) {
        const focusables = getFocusableElements(container);
        (focusables[0] ?? container).focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    document.addEventListener('focusin', handleFocusIn);

    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('focusin', handleFocusIn);

      const previous = previousFocusRef.current;
      if (
        previous &&
        previous.isConnected &&
        !container.contains(previous) &&
        typeof previous.focus === 'function'
      ) {
        previous.focus();
      }
    };
  }, [isOpen]);

  return containerRef;
}
