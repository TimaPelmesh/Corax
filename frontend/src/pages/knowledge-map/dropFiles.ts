const ALLOWED_EXT = new Set([
  '.pdf', '.txt', '.md', '.doc', '.docx', '.xls', '.xlsx', '.csv', '.png', '.jpg', '.jpeg', '.webp',
])

export const WIKI_DROP_ACCEPT =
  '.pdf,.txt,.md,.doc,.docx,.xls,.xlsx,.csv,.png,.jpg,.jpeg,.webp'

type FsEntry = {
  isFile: boolean
  isDirectory: boolean
  name: string
  file?: (ok: (file: File) => void, err?: (error: DOMException) => void) => void
  createReader?: () => {
    readEntries: (ok: (entries: FsEntry[]) => void, err?: (error: DOMException) => void) => void
  }
}

export function isWikiFile(file: File) {
  const dot = file.name.lastIndexOf('.')
  const ext = dot >= 0 ? file.name.slice(dot).toLowerCase() : ''
  return ALLOWED_EXT.has(ext)
}

export function isFileDrag(event: { dataTransfer: DataTransfer | null }) {
  return Array.from(event.dataTransfer?.types || []).includes('Files')
}

function withRelativePath(file: File, rel: string): File {
  try {
    Object.defineProperty(file, 'webkitRelativePath', { value: rel.replace(/\\/g, '/'), configurable: true })
  } catch {
    /* some browsers freeze the property */
  }
  return file
}

async function readEntries(reader: ReturnType<NonNullable<FsEntry['createReader']>>) {
  const out: FsEntry[] = []
  for (;;) {
    const batch = await new Promise<FsEntry[]>((resolve, reject) => reader.readEntries(resolve, reject))
    if (!batch.length) break
    out.push(...batch)
  }
  return out
}

async function walk(entry: FsEntry, prefix: string, files: File[]) {
  if (entry.isFile && entry.file) {
    const file = await new Promise<File>((resolve, reject) => entry.file!(resolve, reject))
    files.push(withRelativePath(file, prefix ? `${prefix}/${file.name}` : file.name))
    return
  }
  if (entry.isDirectory && entry.createReader) {
    const next = prefix ? `${prefix}/${entry.name}` : entry.name
    const children = await readEntries(entry.createReader())
    for (const child of children) await walk(child, next, files)
  }
}

export async function filesFromDrop(dt: DataTransfer): Promise<File[]> {
  const items = Array.from(dt.items || [])
  const entries: FsEntry[] = []
  for (const item of items) {
    const getEntry = (item as DataTransferItem & { webkitGetAsEntry?: () => FsEntry | null }).webkitGetAsEntry
    const entry = getEntry?.call(item) ?? null
    if (entry) entries.push(entry)
  }
  if (!entries.length) return Array.from(dt.files || [])
  const files: File[] = []
  for (const entry of entries) await walk(entry, '', files)
  return files.length ? files : Array.from(dt.files || [])
}

export async function mapLimit<T>(items: T[], limit: number, worker: (item: T) => Promise<void>) {
  if (!items.length) return
  let cursor = 0
  const run = async () => {
    for (;;) {
      const index = cursor
      cursor += 1
      if (index >= items.length) return
      await worker(items[index])
    }
  }
  const workers = Math.min(Math.max(1, limit), items.length)
  await Promise.all(Array.from({ length: workers }, () => run()))
}
