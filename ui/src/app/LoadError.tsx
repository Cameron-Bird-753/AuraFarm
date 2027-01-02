import { useLayoutEffect, useRef } from 'react'

/**
 * The button that tries again. It goes away when a try works, also one that the page
 * made by itself: the keyboard then goes on from the area around it, not from the top.
 */
export function RetryButton({
  label,
  className,
  onRetry,
}: {
  label?: string
  className?: string
  onRetry: () => void
}) {
  const button = useRef<HTMLButtonElement>(null)
  // A layout effect is undone before the button is taken out of the page.
  useLayoutEffect(() => {
    const retry = button.current
    return () => {
      if (retry !== null && document.activeElement === retry) {
        retry.closest<HTMLElement>('[tabindex="-1"]')?.focus({ preventScroll: true })
      }
    }
  }, [])
  return (
    <button ref={button} type="button" className={className} aria-label={label} onClick={onRetry}>
      Retry
    </button>
  )
}

/** What could not be loaded, why, and a way to try again. */
export function LoadError({
  what,
  message,
  onRetry,
}: {
  /** Ends the sentence "Could not load ...". */
  what: string
  message: string
  onRetry: () => void
}) {
  return (
    <div className="load-error" role="alert">
      <p>
        Could not load {what}: {message}
      </p>
      <RetryButton
        label={`Retry: ${what}`}
        onRetry={() => {
          document.querySelector('main')?.focus()
          onRetry()
        }}
      />
    </div>
  )
}
