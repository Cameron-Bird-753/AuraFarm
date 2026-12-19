import type { CheckKind, CheckOutcome, CheckResult } from '../data/types'

/** Small stable string hash (FNV-1a), so a check always gives the same answer. */
export function hashText(text: string): number {
  let hash = 2166136261
  for (let index = 0; index < text.length; index += 1) {
    hash ^= text.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return hash >>> 0
}

/** How long the sample check takes to "run": 300 to 899 ms, stable per input. */
export function sampleCheckDelay(kind: CheckKind, target: string): number {
  return 300 + (hashText(`delay:${kind}:${target}`) % 600)
}

const DETAILS: Record<CheckKind, Record<CheckOutcome, string>> = {
  ping: {
    pass: '4 of 4 replies, average 0.6 ms',
    warn: '4 of 4 replies, average 84 ms (slow)',
    fail: '0 of 4 replies (timeout)',
  },
  dns: {
    pass: 'Answered in 12 ms',
    warn: 'Answered in 640 ms (slow resolver)',
    fail: 'No answer (SERVFAIL)',
  },
  port: {
    pass: 'Port accepts connections',
    warn: 'Connected after 1.8 s',
    fail: 'Connection refused',
  },
  http: {
    pass: 'HTTP 200 in 48 ms',
    warn: 'HTTP 301 redirect',
    fail: 'HTTP 502 from upstream',
  },
  tls: {
    pass: 'Certificate valid for 61 more days',
    warn: 'Certificate expires in 9 days',
    fail: 'Certificate expired',
  },
  traceroute: {
    pass: 'Reached target in 3 hops',
    warn: 'Reached target in 9 hops',
    fail: 'Stopped at hop 2 (no reply)',
  },
}

/**
 * The sample answer for a check: pass, warn or fail and a short detail,
 * stable per (kind, target). Mostly pass; about 1 in 5 warns, 1 in 8 fails.
 */
export function sampleCheck(kind: CheckKind, target: string): CheckResult {
  const roll = hashText(`${kind}:${target}`) % 40
  const outcome: CheckOutcome = roll < 5 ? 'fail' : roll < 13 ? 'warn' : 'pass'
  return {
    kind,
    target,
    outcome,
    detail: DETAILS[kind][outcome],
    durationMs: sampleCheckDelay(kind, target),
  }
}
