import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// Testing Library's automatic cleanup needs a global afterEach; vitest runs
// with globals off, so register it here for every test file.
afterEach(() => {
  cleanup()
})
