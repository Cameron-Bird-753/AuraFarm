import type { Gap } from './types'
import { reasonText } from '../services/reasons'

const HOUR = 3_600_000

/** How long before `now` a time was, rounded down. */
export function ageText(iso: string, now: string): string {
  const hours = Math.floor((Date.parse(now) - Date.parse(iso)) / HOUR)
  if (Number.isNaN(hours)) {
    return 'at an unknown time'
  }
  if (hours < 1) {
    return 'less than an hour ago'
  }
  if (hours < 48) {
    return hours === 1 ? '1 hour ago' : `${hours} hours ago`
  }
  return `${Math.floor(hours / 24)} days ago`
}

export function dateTime(iso: string): string {
  return new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })
}

/** How long a task took, as `3 s`, `12 min` or `2 h 5 min`. */
export function durationText(start: string, end: string): string {
  const seconds = Math.max(0, Math.round((Date.parse(end) - Date.parse(start)) / 1000))
  if (seconds < 60) {
    return `${seconds} s`
  }
  const minutes = Math.round(seconds / 60)
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

function why(reason: string): string {
  if (reason === 'not_allowed') {
    return 'the token is not allowed to see them'
  }
  return reason === 'too_many' ? 'there are too many to read at once' : reasonText(reason)
}

/** One gap for all places that have the same one. */
export function mergeGaps(gaps: Gap[]): Gap[] {
  const merged = new Map<string, Gap>()
  for (const gap of gaps) {
    const key = [gap.instance, gap.area, gap.reason].join(' ')
    const seen = merged.get(key)
    const where = [seen?.where, gap.where].filter((name) => name != null)
    merged.set(key, { ...gap, where: where.length === 0 ? null : where.join(', ') })
  }
  return [...merged.values()]
}

/** What a gap means for the reader, in one or two sentences. */
export function gapText(gap: Gap): string {
  const on = gap.where === null ? '' : ` on ${gap.where}`
  switch (gap.area) {
    case 'files':
      if (gap.reason === 'not_listed') {
        return `A good backup went to storage that is not in the list${gap.where === null ? '' : ` (${gap.where})`}. It counts by its task, but whether the file still exists is not known.`
      }
      if (gap.reason === 'no_task') {
        return `Backup files${on} have the number of a guest here, but no task here made them. They can be from another Proxmox host, so they do not count.`
      }
      return gap.reason === 'not_allowed'
        ? `Backup files${on} are not visible to the token. Proxmox shows them only with rights that the read-only role PVEAuditor does not have. You do not need to change the token: this page goes by the results of the backup tasks. It cannot tell when a file was deleted later.`
        : `Backup files${on} could not be read: ${why(gap.reason)}.`
    case 'jobs':
      return `Backup jobs could not be read: ${why(gap.reason)}. Whether a guest has a job may not be known.`
    case 'tasks':
      return `The task history${on} is incomplete: ${gap.reason === 'not_allowed' ? 'the token sees only its own tasks. It needs the role PVEAuditor on /, for the user and for the token' : why(gap.reason)}. Missing tasks do not mean that nothing happened.`
    case 'logs':
      if (gap.reason === 'unexpected_format') {
        return `A backup log${on} has an unexpected format or is incomplete. Guests it may be about are "Not known" unless something else shows their backup.`
      }
      return gap.reason === 'too_many'
        ? `Not all backup logs${on} were read: ${why(gap.reason)}. Load the page again in a minute to read more.`
        : `Some backup logs${on} could not be read: ${why(gap.reason)}.`
    case 'guests':
      return 'The token may not see every guest, so some can be missing here.'
    case 'rights':
      return `The rights of the token could not be read: ${gap.reason === 'not_allowed' ? 'Proxmox refused it' : why(gap.reason)}. An empty list proves nothing then.`
  }
}
