import test from 'node:test'
import assert from 'node:assert/strict'
import {answerLines, inlineTokens, answerBlocks} from '../src/answer-format.mjs'

test('formats headings, numbered actions, emphasis and evidence as text tokens', () => {
  const lines = answerLines('当前判断\n最新 **2200 ppm**。[E1]\n\n建议检查\n1. 核对采样。')
  assert.deepEqual(lines.map(line=>line.type), ['heading','paragraph','space','heading','item'])
  assert.deepEqual(lines[1].tokens, [{type:'text',text:'最新 '},{type:'strong',text:'2200 ppm'},{type:'text',text:'。'},{type:'citation',text:'[E1]'}])
  assert.equal(lines[4].marker,'1.')
})

test('model-supplied HTML remains plain text', () => {
  assert.deepEqual(inlineTokens('<img src=x onerror=alert(1)>'),[{type:'text',text:'<img src=x onerror=alert(1)>'}])
})

test('renders tables with inline citations and escaped pipes', () => {
  const [table] = answerBlocks('| 指标 | 依据 |\n| :--- | ---: |\n| **湿度** | 60 窗 [E1] |\n| 光照 | a\\|b |')
  assert.equal(table.type, 'table')
  assert.equal(table.rows.length, 2)
  assert.equal(table.rows[0][1].at(-1).type, 'citation')
  assert.equal(table.rows[1][1][0].text, 'a|b')
})

test('code fences preserve literal Markdown and incomplete fences remain readable', () => {
  const [code] = answerBlocks('```python\nprint("**hello** [E1]")\n```')
  assert.equal(code.type, 'code')
  assert.equal(code.language, 'python')
  assert.equal(code.text, 'print("**hello** [E1]")')
  assert.equal(answerBlocks('```\nunfinished')[0].text, 'unfinished')
})

test('groups paragraphs, list starts, nested indentation and quotes', () => {
  const blocks = answerBlocks('## 结论\n第一行\n第二行\n\n3. 检查\n   - 子项\n> 样例说明\n---')
  assert.deepEqual(blocks.map(b => b.type), ['heading', 'paragraph', 'list', 'list', 'quote', 'rule'])
  assert.equal(blocks[0].level, 2)
  assert.equal(blocks[1].tokens[1].text, '\n')
  assert.equal(blocks[2].start, 3)
  assert.equal(blocks[3].items[0].depth, 1)
})

test('only HTTP links become links; script URLs and raw HTML stay text', () => {
  const safe = inlineTokens('[资料](https://example.com) `值` *说明*')
  assert.equal(safe[0].type, 'link')
  assert.equal(safe[2].type, 'code')
  assert.equal(safe[4].type, 'em')
  for (const input of ['[点击](javascript:alert(1))', '<script>alert(1)</script>', '<img src=x onerror=alert(1)>']) {
    assert.deepEqual(inlineTokens(input), [{type:'text', text:input}])
  }
})
