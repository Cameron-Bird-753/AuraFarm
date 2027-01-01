/**
 * What could not be loaded, why, and a way to try again. The button goes away
 * while the page loads, so the keyboard goes on from the main area.
 */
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
      <button
        type="button"
        aria-label={`Retry: ${what}`}
        onClick={() => {
          document.querySelector('main')?.focus()
          onRetry()
        }}
      >
        Retry
      </button>
    </div>
  )
}
