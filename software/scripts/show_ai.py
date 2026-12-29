"""AI岗技能展示编排：中文切片 → 本地向量检索 → 种植助手基于系统数据回答 → 无依据反例。"""
import sys
sys.path.insert(0, 'scripts')
import livekit as kit
print('中文切片：按句子把白灵菇光照资料切成片段', flush=True)
splitter = kit.build_splitter()
for i, c in enumerate(kit.split_chunks(splitter, kit.agronomy_text()), 1):
    print('片段', i, len(c), c[:18])
print('本地向量检索：', kit.demo_question())
index, manifest = kit.rag_index()
print('索引:', manifest['chunks'], '片段；指纹', manifest['fingerprint'][:8])
for h in kit.retrieve(index, kit.demo_question()):
    print(round(float(h.score), 4), h.node.metadata['name'], '第', h.node.metadata['chunk'], '段')
    print('    命中文段:', h.node.text[:40].replace('\n', '').replace('#', '').replace('>', ''))
head = kit.login('admin', required=False)
print('无依据反例：', kit.bad_question())
bad = kit.platform_ask(head, kit.bad_question())
print('反例引用:', len(bad['citations']), bad['answer'])
