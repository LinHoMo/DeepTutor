"""Channel-specific behaviour for the personal learning deployment."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from deeptutor.agents.loop.pipeline import AgenticLoopPipeline
from deeptutor.partners.bus.queue import MessageBus
from deeptutor.partners.channels.qq import QQChannel
from deeptutor.partners.channels.qq_text import original_questions, plain_reply
from deeptutor.services.partners import links
from deeptutor.services.partners.sessions import PartnerSessionStore


def test_direct_account_link_and_message(tmp_path, monkeypatch):
    monkeypatch.setattr(links, '_path', lambda _: tmp_path / 'link.json')
    code = links.issue_link_code('study', 'local-admin').code
    bus = MessageBus()
    channel = QQChannel({'allow_from': ['@linked']}, bus)
    channel.partner_id = 'study'
    send = AsyncMock()
    channel._client = SimpleNamespace(api=SimpleNamespace(post_c2c_message=send))

    def message(index, sender, body):
        return SimpleNamespace(id=str(index), author=SimpleNamespace(user_openid=sender), content=body)

    async def run():
        await channel._on_message(message(1, 'a', '/link ' + code), is_group=True)
        assert bus.inbound_size == bus.outbound_size == 0
        await channel._on_message(message(2, 'a', '/link ' + code))
        reply = await bus.consume_outbound()
        assert '已绑定' in reply.content
        await channel.send(reply)
        assert send.await_args.kwargs['msg_id'] == '2'
        await channel._on_message(message(3, 'b', '/link ' + code))
        assert '已绑定' not in (await bus.consume_outbound()).content
        await channel._on_message(message(4, 'a', '你好'))
        await channel._on_message(message(4, 'a', '你好'))
        assert bus.inbound_size == 1
        assert (await bus.consume_inbound()).content == '你好'

    asyncio.run(run())


def test_qq_history_and_formula_rendering(tmp_path):
    raw = r"""**第 1 题（高数）**
求极限 $$\lim_{x\to 0}\left(\frac{1}{\sin^2 x}-\frac{1}{x^2}\right)$$
[[answer:q1]]

**第 2 题（线代）**
$A^2=A$，求 $r(A)+r(A-E)$。
[[answer:q2]]
"""
    text = plain_reply(raw)
    assert 'lim(x→0) (1/(sin² x) − 1/x²)' in text
    assert 'A² = A' in text
    assert '[[answer:' not in text and '**' not in text
    assert plain_reply(r'$P(A\mid B)$') == 'P(A | B)'
    assert plain_reply(r'$\Delta s>0$') == 'Δs > 0'
    assert plain_reply(r'$\frac{a+b}{c+d}$') == '(a + b)/(c + d)'
    store = PartnerSessionStore(tmp_path)
    store.append('qq:1', 'assistant', raw, channel='qq')
    store.append('web:1', 'assistant', raw, channel='web')
    assert store.messages('qq:1')[0]['content'] == text
    assert store.messages_page('qq:1')['messages'][0]['content'] == text
    assert store.messages('web:1')[0]['content'] == raw
    assert store._read_records('qq:1')[0]['content'] == raw


def test_qq_skips_automatic_search_only():
    pipeline = object.__new__(AgenticLoopPipeline)
    pipeline._coexisting_rag_kbs = lambda context: context.knowledge_bases
    pipeline._capability_skips_kb_seed = lambda context: False
    pipeline._seed_search_one_kb = AsyncMock(return_value=None)
    context = SimpleNamespace(user_message='你好', knowledge_bases=['algebra', 'thermo'],
                              metadata={'source': 'partner', 'channel': 'qq'})
    assert asyncio.run(pipeline._retrieve_kb_seed_block(context, None)) == ''
    pipeline._seed_search_one_kb.assert_not_called()
    assert context.knowledge_bases == ['algebra', 'thermo']
    context.metadata['channel'] = 'web'
    asyncio.run(pipeline._retrieve_kb_seed_block(context, None))
    assert pipeline._seed_search_one_kb.await_count == 2


def test_qq_memory_prioritizes_visible_turns_and_replays_the_original(tmp_path):
    store = PartnerSessionStore(tmp_path)
    key = 'qq:student'
    for first in (1, 5):
        questions = '\n\n'.join(f'**第 {i} 题（高数）**\n原题 {i}' for i in range(first, first + 4))
        store.append(key, 'user', '出题考考我', channel='qq')
        model_turn = {'version': 1, 'messages': [
            {'role': 'user', 'content': 'x' * 28000}, {'role': 'assistant', 'content': questions},
        ]}
        store.append(key, 'assistant', questions, channel='qq', metadata={'model_turn': model_turn})
    store.append(key, 'user', '八道题重新发给我看看', channel='qq')
    store.append(key, 'assistant', '【第1题 · 高数】\n错误替换', channel='qq')
    history = store.model_history(key)
    assert len(history) == 6 and '原题 1' in history[1]['content']
    original = original_questions('八道题重新发给我看看', store.messages(key))
    assert all(f'原题 {i}' in original for i in range(1, 9))
    assert '错误替换' not in original
    assert original_questions('重发第3题', store.messages(key)) == '【第3题 · 高数】\n原题 3'
    assert original_questions('再出八道题', store.messages(key)) is None
    assert original_questions('重发第3题', store.messages('qq:other')) is None
