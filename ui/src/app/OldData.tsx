import type { Old } from '../data/useLive'
import { shortTime } from './time'

/**
 * Says that the data below is not the state of now, since when and why; nothing while
 * it is. A page with several sources gives them all and gets one line, with the oldest time.
 */
export function OldData({ of }: { of: readonly (Old | null | undefined)[] }) {
  const old = of.filter((item) => item != null)
  const message = old.find((item) => item.message !== null)?.message
  return (
    // Always mounted, so that a screen reader hears the line when it appears.
    <div className="old-data-line" aria-live="polite">
      {old.length > 0 && (
        <p className="old-data">
          Old data, read at {shortTime(Math.min(...old.map((item) => item.readAt)))}.{' '}
          {message === undefined ? 'Reading it again…' : `Could not refresh: ${message}.`}
        </p>
      )}
    </div>
  )
}
