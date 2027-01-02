/** A moment as short local text: the time, with the date when it was not today. */
export function shortTime(ms: number): string {
  const date = new Date(ms)
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString()
    : date.toLocaleString()
}
