import pytest

from t3rig.t3.t3 import T3Error
from t3rig.t3.threads import T3Code


class Tools:
    def __init__(self):
        self.calls = []
        self.fail = False

    def call(self, tool, **arguments):
        self.calls.append((tool, arguments))
        if self.fail:
            raise T3Error("session gone")
        return {}


def test_t3code_signs_in_once_and_again_after_a_failure():
    tools, connects = Tools(), []

    def connect():
        connects.append(1)
        return tools

    t3 = T3Code(cli=object(), connect=connect)
    assert connects == []  # Nothing signs in until an action needs /mcp.
    t3.interrupt("a", reason="why")
    t3.archive("a")
    t3.settle("a")
    assert len(connects) == 1
    assert tools.calls == [
        ("t3_thread_interrupt", {"threadId": "a", "reason": "why"}),
        ("t3_thread_organize", {"action": "archive", "threadId": "a"}),
        ("t3_thread_organize", {"action": "settle", "threadId": "a"}),
    ]
    tools.fail = True
    with pytest.raises(T3Error):
        t3.archive("a")
    tools.fail = False
    t3.archive("a")
    assert len(connects) == 2
