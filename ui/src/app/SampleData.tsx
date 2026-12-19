import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'

interface SampleRegistry {
  /** Number of mounted components that currently show sample data. */
  count: number
  change: (delta: number) => void
}

const SampleContext = createContext<SampleRegistry>({ count: 0, change: () => undefined })

/** Counts the components on the page that show sample data (for the top bar pill). */
export function SampleDataProvider({ children }: { children: ReactNode }) {
  const [count, setCount] = useState(0)
  const change = useCallback((delta: number) => setCount((current) => current + delta), [])
  const value = useMemo(() => ({ count, change }), [count, change])
  return <SampleContext.Provider value={value}>{children}</SampleContext.Provider>
}

/** True while any mounted component has declared that it shows sample data. */
export function useShowsSampleData(): boolean {
  return useContext(SampleContext).count > 0
}

/** A page or panel calls this with true while it shows sample data. */
export function useDeclareSample(isSample: boolean): void {
  const { change } = useContext(SampleContext)
  useEffect(() => {
    if (!isSample) {
      return undefined
    }
    change(1)
    return () => {
      change(-1)
    }
  }, [isSample, change])
}
