// Parse a small, safe text-only subset of model Markdown. Vue escapes every token.
export function inlineTokens(text) {
  const parts = String(text).split(/(`[^`\n]+`|\*\*[^*\n]+\*\*|\[E\d+\]|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|\*[^*\n]+\*)/g).filter(Boolean)
  return parts.map(part => {
    if (/^`[^`\n]+`$/.test(part)) return {type:'code', text:part.slice(1,-1)}
    if (/^\*\*[^*\n]+\*\*$/.test(part)) return {type:'strong', text:part.slice(2,-2)}
    if (/^\[E\d+\]$/.test(part)) return {type:'citation', text:part}
    const link = part.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/)
    if (link) return {type:'link', text:link[1], href:link[2]}
    if (/^\*[^*\n]+\*$/.test(part)) return {type:'em', text:part.slice(1,-1)}
    return {type:'text', text:part}
  })
}

// Structured blocks only: model HTML is always rendered through Vue text nodes.
export function answerBlocks(answer) {
  const lines = String(answer || '').replace(/\r\n?/g, '\n').split('\n')
  const blocks = []
  const cells = line => line.trim().replace(/^\|/, '').replace(/\|$/, '').split(/(?<!\\)\|/).map(cell => cell.trim().replace(/\\\|/g, '|'))
  const divider = line => cells(line).length > 1 && cells(line).every(cell => /^:?-{3,}:?$/.test(cell))
  for (let i = 0; i < lines.length; i++) {
    const text = lines[i].trim()
    if (!text) continue
    const fence = text.match(/^(`{3,}|~{3,})([\w+-]*)\s*$/)
    if (fence) {
      const content = []
      while (i + 1 < lines.length && !new RegExp(`^${fence[1][0]}{${fence[1].length},}\\s*$`).test(lines[i + 1].trim())) content.push(lines[++i])
      if (i + 1 < lines.length) i++
      blocks.push({type:'code', language:fence[2], text:content.join('\n')})
      continue
    }
    if (i + 1 < lines.length && text.includes('|') && divider(lines[i + 1])) {
      const headers = cells(text), rows = []
      i++
      while (i + 1 < lines.length && lines[i + 1].trim().includes('|') && lines[i + 1].trim()) {
        const row = cells(lines[++i])
        rows.push(headers.map((_, index) => inlineTokens(row[index] || '')))
      }
      blocks.push({type:'table', headers:headers.map(inlineTokens), rows})
      continue
    }
    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(text)) { blocks.push({type:'rule'}); continue }
    if (/^>\s?/.test(text)) {
      blocks.push({type:'quote', tokens:inlineTokens(text.replace(/^>\s?/, ''))})
      continue
    }
    const line = answerLines(text)[0]
    if (line.type === 'item') {
      const ordered = /^\d/.test(line.marker)
      const depth = Math.floor((lines[i].match(/^\s*/)[0].length) / 2)
      const previous = blocks.at(-1)
      if (previous?.type === 'list' && previous.ordered === ordered) previous.items.push({...line, depth})
      else blocks.push({type:'list', ordered, start:ordered ? parseInt(line.marker) : 1, items:[{...line, depth}]})
    } else if (line.type === 'heading') {
      blocks.push({...line, level: Math.min(text.match(/^#+/)?.[0].length || 3, 4)})
    } else if (blocks.at(-1)?.type === 'paragraph' && i > 0 && lines[i - 1].trim()) {
      blocks.at(-1).tokens.push({type:'text', text:'\n'}, ...line.tokens)
    } else blocks.push(line)
  }
  return blocks
}

export function answerLines(answer) {
  return String(answer || '').replace(/\r\n?/g,'\n').split('\n').map(line => {
    const trimmed = line.trim()
    if (!trimmed) return {type:'space', tokens:[]}
    const heading = trimmed.match(/^#{1,4}\s+(.+)$/) ||
      trimmed.match(/^\*\*(当前判断|建议检查|判断依据|当前情况|建议处理|注意事项|处理建议)\*\*[：:]?$/) ||
      trimmed.match(/^(当前判断|建议检查|判断依据|当前情况|建议处理|注意事项|处理建议)[：:]?$/)
    if (heading) return {type:'heading', tokens:inlineTokens(heading[1])}
    const item = trimmed.match(/^(\d{1,2}[.、]|[-*])\s+(.+)$/)
    if (item) return {type:'item', marker:item[1], tokens:inlineTokens(item[2])}
    return {type:'paragraph', tokens:inlineTokens(trimmed)}
  })
}
