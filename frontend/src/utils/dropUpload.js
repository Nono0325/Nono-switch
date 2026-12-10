// 共用瀏覽器拖曳資料夾／多檔遞迴解析工具（支援 Chrome / Edge / Safari / Firefox）

function readAllDirectoryEntries(reader) {
  return new Promise((resolve) => {
    const out = []
    const step = () => {
      reader.readEntries(
        (batch) => {
          if (!batch || !batch.length) {
            resolve(out)
          } else {
            out.push(...batch)
            step()
          }
        },
        () => resolve(out)
      )
    }
    step()
  })
}

async function walkFileSystemEntry(entry, prefix, results) {
  if (!entry) return
  if (entry.isFile) {
    const file = await new Promise((resolve) => entry.file(resolve, () => resolve(null)))
    if (file) {
      const relPath = prefix ? `${prefix}/${file.name}` : file.name
      results.push({ file, relPath })
    }
    return
  }
  if (entry.isDirectory) {
    const nextPrefix = prefix ? `${prefix}/${entry.name}` : entry.name
    const reader = entry.createReader()
    const children = await readAllDirectoryEntries(reader)
    for (const child of children) {
      await walkFileSystemEntry(child, nextPrefix, results)
    }
  }
}

/**
 * 解析 DragEvent.dataTransfer，回傳 [{ file: File, relPath: string }]
 * 若拖入資料夾「作業系統/Week01/Lab.pdf」，relPath 即為 "作業系統/Week01/Lab.pdf"
 */
export async function collectDroppedEntries(dataTransfer) {
  const results = []
  const items = Array.from(dataTransfer?.items || [])
  const hasEntryApi = items.some((it) => typeof it.webkitGetAsEntry === 'function')

  if (hasEntryApi) {
    const entries = items
      .map((it) => (typeof it.webkitGetAsEntry === 'function' ? it.webkitGetAsEntry() : null))
      .filter(Boolean)
    for (const entry of entries) {
      await walkFileSystemEntry(entry, '', results)
    }
  }

  if (!results.length && dataTransfer?.files?.length) {
    for (const file of Array.from(dataTransfer.files)) {
      results.push({ file, relPath: file.webkitRelativePath || file.name })
    }
  }
  return results
}

/**
 * 解析 <input type="file"> 或 <input type="file" webkitdirectory> 選取結果
 */
export function collectInputEntries(fileList) {
  return Array.from(fileList || []).map((file) => ({
    file,
    relPath: file.webkitRelativePath || file.name
  }))
}

/**
 * 格式化剩餘／耗時秒數為人性化字串
 */
export function formatDuration(secs) {
  if (!Number.isFinite(secs) || secs < 0) return '--'
  const s = Math.round(secs)
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  const r = s % 60
  if (m < 60) return `${m}m ${r}s`
  const h = Math.floor(m / 60)
  return `${h}h ${m % 60}m`
}
