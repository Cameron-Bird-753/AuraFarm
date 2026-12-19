import type { LogLine, LogSeverity } from '../data/types'

interface Template {
  service: string
  host: string
  source: string
  severity: LogSeverity
  message: string
}

// Hosts and services are from inventory/demo; the lines are made up.
const TEMPLATES: readonly Template[] = [
  { service: 'dns', host: 'pve1', source: 'journald', severity: 'info', message: 'Resolver cache flushed (3412 entries)' },
  { service: 'dns', host: 'pve1', source: 'journald', severity: 'warning', message: 'Upstream 9.9.9.9 answered slowly (410 ms)' },
  { service: 'media', host: 'pve2', source: 'docker', severity: 'info', message: 'Library scan finished: 12 new items' },
  { service: 'media', host: 'pve2', source: 'docker', severity: 'error', message: 'Transcode failed: no free hardware slot' },
  { service: 'media-share', host: 'truenas', source: 'syslog', severity: 'info', message: 'SMB session opened by a Users VLAN client' },
  { service: 'storage', host: 'truenas', source: 'syslog', severity: 'warning', message: 'Pool scratch is DEGRADED: disk sdc has read errors' },
  { service: 'storage', host: 'truenas', source: 'syslog', severity: 'info', message: 'Scrub of pool tank finished with 0 errors' },
  { service: 'docs', host: 'pve2', source: 'docker', severity: 'debug', message: 'GET /health 200 2 ms' },
  { service: 'docs', host: 'pve2', source: 'docker', severity: 'error', message: 'Database connection reset by peer' },
  { service: 'home', host: 'homeassistant', source: 'supervisor', severity: 'warning', message: 'Entity light.kitchen unavailable for 2 minutes' },
  { service: 'home', host: 'homeassistant', source: 'supervisor', severity: 'info', message: 'Automation "evening lights" ran' },
  { service: 'firewall', host: 'opnsense', source: 'filterlog', severity: 'info', message: 'Blocked 14 inbound packets on WAN' },
  { service: 'firewall', host: 'opnsense', source: 'filterlog', severity: 'error', message: 'Gateway WAN_DHCP lost for 8 seconds' },
]

/** Fixed start so the sample is the same on every run. */
const BASE_TIME = Date.parse('2026-12-06T12:00:00Z')

/** 78 sample log lines, one every 7 minutes going back from the base time. */
export const SAMPLE_LOGS: readonly LogLine[] = Array.from({ length: 78 }, (_, index) => {
  const template = TEMPLATES[(index * 5) % TEMPLATES.length]
  return {
    id: `log-${index + 1}`,
    time: new Date(BASE_TIME - index * 7 * 60_000).toISOString(),
    severity: template.severity,
    service: template.service,
    host: template.host,
    source: template.source,
    message: template.message,
  }
})
