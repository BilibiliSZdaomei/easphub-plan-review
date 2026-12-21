// The popover and the row's second-click handler share one draft. Write through
// on each edit so closing the editor or receiving another row's save cannot
// restore stale text. A queued decision captures the string at confirmation.
export function quickReviewNotes(notes: Map<string, string>, versionId: string) {
  const key = (id: string) => versionId + '/' + id
  return {
    readReason: (id: string) => notes.get(key(id)) ?? '',
    rememberReason(id: string, text: string) {
      if (text) notes.set(key(id), text)
      else notes.delete(key(id))
    },
  }
}
