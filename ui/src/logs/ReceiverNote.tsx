import type { LogStatus } from '../data/logs'
import { formatTime } from './format'

function HowTo() {
  return (
    <details className="logs-howto">
      <summary>How to switch it on</summary>
      <ol>
        <li>
          Syslog is how routers, storage boxes and Linux machines send their log lines. On the
          hub&apos;s machine, set the hub&apos;s own address and a free port, then restart the hub:
          <code>AURAFARM_SYSLOG=10.0.0.5:5514</code>
        </li>
        <li>On each device, set remote syslog to that address and port, UDP or TCP.</li>
        <li>
          Lines are taken from hosts in the inventory only. Add other senders with
          <code>AURAFARM_SYSLOG_ALLOW=10.0.0.9,10.0.20.0/24</code>
        </li>
        <li>
          A UDP sender can be forged. Let the firewall open the port to your devices only, and do
          not take a line for proof.
        </li>
      </ol>
    </details>
  )
}

function plural(count: number, one: string, many: string): string {
  return `${count.toLocaleString()} ${count === 1 ? one : many}`
}

/** Whether the hub takes lines from the network, and what it could not keep. */
export function ReceiverNote({ status }: { status: LogStatus }) {
  const { receiver, counts } = status
  return (
    <section className="logs-receiver" aria-label="Syslog receiver">
      {receiver.state === 'off' && (
        <p>The syslog receiver is off, so the hub only writes down its own events.</p>
      )}
      {receiver.state === 'failed' && (
        <p className="logs-bad">
          The hub cannot listen for syslog on {receiver.listen}: {receiver.error}. Change
          AURAFARM_SYSLOG and restart the hub.
        </p>
      )}
      {receiver.state === 'on' && (
        <p>
          Listening for syslog on {receiver.listen}.{' '}
          {plural(counts.received, 'line', 'lines')} received since {formatTime(status.since)}.
        </p>
      )}
      {counts.dropped > 0 && (
        <p className="logs-warn">
          {plural(counts.dropped, 'line was', 'lines were')} dropped: too many at once, or the
          database did not take them.
        </p>
      )}
      {counts.refused > 0 && (
        <p className="logs-warn">
          {plural(counts.refused, 'line was', 'lines were')} refused, the last from{' '}
          {status.last_refused}: not a host in the inventory and not in AURAFARM_SYSLOG_ALLOW.
        </p>
      )}
      {receiver.state === 'off' && <HowTo />}
      <p>
        {plural(status.kept.lines, 'line', 'lines')} kept, for {status.kept.max_days} days and up to{' '}
        {status.kept.max_lines.toLocaleString()} lines.
      </p>
    </section>
  )
}
