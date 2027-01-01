import { useEffect, useRef } from 'react'

import { ApiError } from '../api/client'
import './auth.css'

export interface Message {
  kind: 'error' | 'done'
  text: string
}

/** "in 40 seconds" or "in 12 minutes", rounded up; without a number, "in a few minutes". */
function wait(seconds: number | null): string {
  if (seconds === null) {
    return 'in a few minutes'
  }
  const [count, unit] = seconds < 60 ? [Math.max(seconds, 1), 'second'] : [Math.ceil(seconds / 60), 'minute']
  return `in ${count} ${unit}${count === 1 ? '' : 's'}`
}

/** The message for a failed call: `what` went wrong and the hub's own text, or when to try again. */
export function failure(what: string, error: unknown): Message {
  if (!(error instanceof ApiError)) {
    return { kind: 'error', text: `${what}: the hub cannot be reached` }
  }
  if (error.status === 429) {
    // The hub says why: too many failed tries, or too busy to check a password now.
    const why = error.message.charAt(0).toUpperCase() + error.message.slice(1)
    return { kind: 'error', text: `${why}. Try again ${wait(error.retryAfter)}.` }
  }
  return { kind: 'error', text: `${what}: ${error.message}` }
}

/**
 * The one line under which a form says how it went. It takes the focus for each
 * new message, because the button that was pressed has been disabled meanwhile.
 */
export function FormMessage({ message }: { message: Message | null }) {
  const line = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    line.current?.focus()
  }, [message])
  if (message === null) {
    return null
  }
  return (
    <p
      ref={line}
      className="form-message"
      data-kind={message.kind}
      role={message.kind === 'error' ? 'alert' : 'status'}
      tabIndex={-1}
    >
      {message.text}
    </p>
  )
}
