import { useState } from 'react'

import { PAGE_MS } from '../api/refresh'
import { useApi } from '../api/useApi'
import { LoadError } from '../app/LoadError'
import { OldData } from '../app/OldData'
import { formatBytes } from '../dashboard/bytes'
import { ageText, dateTime } from './format'
import { NotRead, ServiceLinks } from './parts'
import type { Backups, BackupState, GuestBackup } from './types'
import './backups.css'

/** Every state, what needs care first, with its label. */
const STATES: readonly [BackupState, string][] = [
  ['failed', 'Failed'],
  ['never', 'None found'],
  ['old', 'Old'],
  ['unknown', 'Not known'],
  ['fine', 'Fine'],
]
const ORDER = STATES.map(([state]) => state)
const LABEL = new Map(STATES)

const JOB_TEXT: Record<GuestBackup['job'], string> = {
  yes: 'Yes',
  none: 'No job',
  disabled: 'Job is turned off',
  unknown: 'Not known',
}

function noneText(guest: GuestBackup): string {
  if (guest.state === 'never') {
    return guest.history_from === null
      ? 'None found'
      : `None since ${dateTime(guest.history_from)}, where the task history starts`
  }
  if (guest.history_from !== null) {
    return `None seen, but the task history only starts ${dateTime(guest.history_from)} or has holes, or a backup is running`
  }
  return 'Not known: the task history could not be read completely'
}

function GuestRow({ guest, now }: { guest: GuestBackup; now: string }) {
  const good = guest.last_good
  const failed = guest.last_failed
  return (
    <tr>
      <th scope="row">
        <a href={`#/changes/${encodeURIComponent(guest.id)}`}>{guest.name}</a>
        <span className="backups-sub">
          {guest.kind === 'lxc' ? 'Container' : 'VM'}
          {guest.template && ' template'} on {guest.node}
        </span>
        <ServiceLinks services={guest.services} />
      </th>
      <td>
        <span className="backups-state" data-state={guest.state}>
          {LABEL.get(guest.state) ?? guest.state}
        </span>
      </td>
      <td>
        {good === null ? (
          noneText(guest)
        ) : (
          <>
            {ageText(good.at, now)}
            <time className="backups-sub" dateTime={good.at}>
              {dateTime(good.at)}
            </time>
          </>
        )}
      </td>
      <td>
        {good === null ? '–' : good.size_bytes === null ? 'Not known' : formatBytes(good.size_bytes)}
      </td>
      <td>
        {failed === null ? (
          guest.state === 'unknown' ? 'Not known' : 'None seen'
        ) : (
          <>
            {failed.reason ?? 'No reason given'}
            <time className="backups-sub" dateTime={failed.at}>
              {dateTime(failed.at)}
            </time>
          </>
        )}
      </td>
      <td data-warn={guest.job === 'none' || guest.job === 'disabled' || undefined}>
        {JOB_TEXT[guest.job]}
      </td>
    </tr>
  )
}

function GuestTable({ data }: { data: Backups }) {
  const guests = [...data.guests].sort(
    (a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state) || a.name.localeCompare(b.name),
  )
  if (guests.length === 0) {
    return (
      <p className="page-note">
        {data.errors.length > 0 || data.gaps.length > 0
          ? 'No VMs or containers could be read.'
          : 'No VMs or containers found. They come from a Proxmox adapter.'}
      </p>
    )
  }
  return (
    <>
      <ul className="backups-counts" aria-label="Guests by state">
        {STATES.map(([state, label]) => (
          <li key={state} className="backups-state" data-state={state}>
            {label}: {guests.filter((guest) => guest.state === state).length}
          </li>
        ))}
      </ul>
      <div className="table-scroll">
        <table className="todo-table backups-table" aria-label="Backups by guest">
          <thead>
            <tr>
              <th scope="col">Guest</th>
              <th scope="col">State</th>
              <th scope="col">Last good backup</th>
              <th scope="col">Size</th>
              <th scope="col">Last failure</th>
              <th scope="col">In a backup job</th>
            </tr>
          </thead>
          <tbody>
            {guests.map((guest) => (
              <GuestRow key={guest.id} guest={guest} now={data.checked_at} />
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

function Jobs({ data }: { data: Backups }) {
  const unread = data.gaps.some((gap) => gap.area === 'jobs') || data.errors.length > 0
  return (
    <section aria-labelledby="backup-jobs-title">
      <h3 id="backup-jobs-title">Backup jobs</h3>
      {data.jobs.length === 0 ? (
        <p className="page-note">
          {unread ? 'Not known: the jobs could not be read.' : 'No backup jobs are set up.'}
        </p>
      ) : (
        <div className="table-scroll">
          <table className="todo-table" aria-label="Backup jobs">
            <thead>
              <tr>
                <th scope="col">Job</th>
                <th scope="col">Covers</th>
                <th scope="col">Schedule</th>
                <th scope="col">Next run</th>
                <th scope="col">Storage</th>
              </tr>
            </thead>
            <tbody>
              {data.jobs.map((job, index) => (
                <tr key={`${job.instance} ${job.id} ${index}`}>
                  <td>
                    {job.id}
                    <span className="backups-sub">{job.instance}</span>
                  </td>
                  <td>{job.covers}</td>
                  <td>{job.schedule ?? 'None'}</td>
                  <td>
                    {!job.enabled
                      ? 'Turned off'
                      : job.next_run === null
                        ? 'Not known'
                        : dateTime(job.next_run)}
                  </td>
                  <td>{job.storage ?? 'Default'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function Storages({ data }: { data: Backups }) {
  if (data.storages.length === 0) {
    return null
  }
  return (
    <section aria-labelledby="backup-storage-title">
      <h3 id="backup-storage-title">Storage that takes backups</h3>
      <ul className="backups-gaps">
        {data.storages.map((storage) => (
          <li key={`${storage.instance} ${storage.node} ${storage.name}`}>
            <strong>{storage.name}</strong> on {storage.node}:{' '}
            {storage.used_bytes === null || !storage.total_bytes
              ? 'use not known'
              : `${formatBytes(storage.used_bytes)} of ${formatBytes(storage.total_bytes)} used (${Math.round((100 * storage.used_bytes) / storage.total_bytes)}%)`}
          </li>
        ))}
      </ul>
    </section>
  )
}

function Content({ again, onReload }: { again: boolean; onReload: () => void }) {
  const load = useApi<Backups>('/api/backups', PAGE_MS)
  if (load.state === 'loading') {
    return <p className="page-note">Loading backups…</p>
  }
  if (load.state === 'error') {
    return <LoadError what="backups" message={load.message} onRetry={load.retry} />
  }
  const data = load.data
  const days = data.max_age_days
  return (
    <div className="backups">
      <OldData of={[load.old]} />
      <div className="backups-bar">
        <p className="page-note">
          A backup counts as old after {days} {days === 1 ? 'day' : 'days'}. Good means that Proxmox
          finished it without an error. Nothing here tests whether it can be restored.
        </p>
        {/* Pressing it replaces the page with a loading text: take the focus back after that. */}
        <button type="button" autoFocus={again} onClick={onReload}>
          Load again
        </button>
      </div>
      {data.job_failures.map((failure) => (
        <p key={`${failure.instance} ${failure.node}`} className="backups-alert">
          The last backup job on {failure.node} failed {ageText(failure.at, data.checked_at)}:{' '}
          {failure.reason ?? 'no reason given'}. It is not known which guests it was for, so their
          state below can look better than it is.
        </p>
      ))}
      <GuestTable data={data} />
      <NotRead errors={data.errors} gaps={data.gaps} />
      <Jobs data={data} />
      <Storages data={data} />
    </div>
  )
}

/** Backups per VM and container, from `GET /api/backups`. */
export function BackupsPage() {
  const [round, setRound] = useState(0)
  return <Content key={round} again={round > 0} onReload={() => setRound(round + 1)} />
}
