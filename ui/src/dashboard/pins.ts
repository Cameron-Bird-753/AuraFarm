import { useEffect, useState } from 'react'

/** localStorage key holding the pinned service ids (a JSON array of strings). */
export const PINS_KEY = 'aurafarm.pins'

/** Read the pinned ids; anything unreadable or not a string array counts as no pins. */
export function loadPins(): string[] {
  try {
    const parsed: unknown = JSON.parse(window.localStorage.getItem(PINS_KEY) ?? '[]')
    return Array.isArray(parsed)
      ? parsed.filter((item): item is string => typeof item === 'string')
      : []
  } catch {
    return []
  }
}

function savePins(pins: string[]): void {
  try {
    window.localStorage.setItem(PINS_KEY, JSON.stringify(pins))
  } catch {
    // Storage may be full or blocked: the pins then last for this page view only.
  }
}

/** The pinned service ids, a toggle, and a check. Ids only are stored. */
export function usePins(): {
  pins: string[]
  isPinned: (id: string) => boolean
  toggle: (id: string) => void
} {
  const [pins, setPins] = useState<string[]>(loadPins)

  // Another tab changed them: without this, the next toggle here would undo that.
  useEffect(() => {
    function onStorage(event: StorageEvent) {
      if (event.key === PINS_KEY) {
        setPins(loadPins())
      }
    }
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  function toggle(id: string) {
    const next = pins.includes(id) ? pins.filter((pin) => pin !== id) : [...pins, id]
    setPins(next)
    savePins(next)
  }

  return { pins, isPinned: (id) => pins.includes(id), toggle }
}
