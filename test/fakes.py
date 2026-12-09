"""测试用的假大模型客户端：不联网、不花钱、结果确定。

用法：
    client = FakeClient([intent_reply("chat"), text_reply("你好呀")])

每次调用 client.chat.completions.create 会按顺序消费一个预设响应，
并把收到的参数记进 client.calls，方便断言（例如闲聊时有没有带 tools）。
"""

import json
from types import SimpleNamespace

EMBED_DIM = 1024


def intent_reply(intent: str) -> tuple:
    """非流式的意图分类响应，内容就是模型该输出的 JSON。"""
    return ("intent", intent)


def text_reply(text: str) -> tuple:
    """流式文本回复，会拆成多个分片模拟真实流。"""
    return ("text", text)


def tool_call(name: str, arguments: dict) -> tuple:
    """流式的工具调用响应。"""
    return ("tool", name, arguments)


def error_reply(message: str = "模型调用失败") -> tuple:
    """模拟一次失败的模型调用，用于测试异常分支。"""
    return ("raise", message)


def _usage(prompt_tokens: int = 100, completion_tokens: int = 20, cached: int = 0):
    return SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
    )


def _chunk(content=None, tool_calls=None):
    return SimpleNamespace(
        usage=None,
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(content=content, tool_calls=tool_calls)
            )
        ],
    )


def _tail(prompt_tokens: int = 100, completion_tokens: int = 20):
    """最后一帧只带 usage、不带 choices，和真实流一致。"""
    return SimpleNamespace(usage=_usage(prompt_tokens, completion_tokens), choices=[])


async def _stream(chunks):
    for chunk in chunks:
        yield chunk


class FakeEmbeddings:
    def __init__(self, client: "FakeClient"):
        self.client = client

    async def create(self, model: str, input: list[str]):
        self.client.calls.append({"type": "embedding", "model": model, "input": input})
        return SimpleNamespace(
            data=[
                SimpleNamespace(index=i, embedding=[0.01] * EMBED_DIM)
                for i in range(len(input))
            ],
            usage=SimpleNamespace(prompt_tokens=len(input) * 10),
        )


class FakeCompletions:
    def __init__(self, client: "FakeClient"):
        self.client = client

    async def create(self, **kwargs):
        self.client.calls.append({"type": "chat", **kwargs})
        if not self.client.script:
            raise AssertionError("FakeClient 的预设响应已用尽，检查测试里要了几次模型调用")
        spec = self.client.script.pop(0)
        kind = spec[0]
        if kind == "intent":
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=json.dumps({"intent": spec[1]}))
                    )
                ],
                usage=_usage(30, 5),
            )
        if kind == "text":
            text = spec[1]
            pieces = [text[i : i + 2] for i in range(0, len(text), 2)]
            return _stream([_chunk(content=p) for p in pieces] + [_tail()])
        if kind == "tool":
            _, name, arguments = spec
            frame = _chunk(
                tool_calls=[
                    SimpleNamespace(
                        index=0,
                        id=f"call_{self.client.tool_seq}",
                        function=SimpleNamespace(
                            name=name,
                            arguments=json.dumps(arguments, ensure_ascii=False),
                        ),
                    )
                ]
            )
            self.client.tool_seq += 1
            return _stream([frame, _tail()])
        if kind == "raise":
            raise RuntimeError(spec[1])
        raise AssertionError(f"未知的预设类型：{kind}")


class FakeClient:
    def __init__(self, script: list | None = None):
        self.script = list(script or [])
        self.calls: list[dict] = []
        self.tool_seq = 0
        self.chat = SimpleNamespace(completions=FakeCompletions(self))
        self.embeddings = FakeEmbeddings(self)
