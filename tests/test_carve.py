import importlib.util, json, pathlib
p = pathlib.Path(__file__).parents[1] / "plugins/linux/agent_asks.py"
spec = importlib.util.spec_from_file_location("agent_asks", p)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

CASES = {
    "anthropic call": ('"tool_use"', {"type": "tool_use", "id": "t1", "name": "bash", "input": {"command": "ls"}}, 1, 0),
    "anthropic result": ('"tool_result"', {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "no"}, 0, 1),
    "responses call": ('"function_call"', {"type": "function_call", "name": "shell", "arguments": '{"command": "ls {}"}', "call_id": "c1"}, 1, 0),
    "responses result": ('"function_call_output"', {"type": "function_call_output", "call_id": "c1", "output": "x"}, 0, 1),
    "chat call": ('"tool_calls"', {"role": "assistant", "tool_calls": [{"id": "a", "function": {"name": "f", "arguments": "{}"}}, {"id": "b", "function": {"name": "g", "arguments": "{}"}}]}, 2, 0),
    "chat result": ('"tool_call_id"', {"role": "tool", "tool_call_id": "a", "content": "x"}, 0, 1),
    "mcp call": ('"jsonrpc"', {"method": "tools/call", "params": {"name": "read", "arguments": {"p": "é"}}, "jsonrpc": "2.0", "id": 3}, 1, 0),
    "mcp error": ('"jsonrpc"', {"jsonrpc": "2.0", "id": 3, "error": {"code": -1}}, 0, 1),
}

def blob(obj, enc):
    pad = "junk{ \" }{".encode(enc)
    return b"\x00\x01" * 8 + pad + ('{"messages": [' + json.dumps(obj, ensure_ascii=False) + "], ").encode(enc) + b"\x00" * 9 + b"tail}"

def test_formats_both_widths():
    for name, (marker, obj, calls, results) in CASES.items():
        for enc in ("utf-8", "utf-16-le"):
            data = blob(obj, enc)
            got = m.carve(data, data.find(marker.encode(enc)), enc != "utf-8")
            assert got and got[1] == obj, (name, enc)
            c, r = m.classify(got[1])
            assert (len(c), len(r)) == (calls, results), name

def test_damaged_and_lookalikes():
    cut = b'{"type": "tool_use", "id": "t1", "name": "ba\x00sh", "input": {}}'
    assert m.carve(cut, cut.find(b'"tool_use"'), False) is None
    schema = b'{"type": "string", "enum": ["tool_use", "text"]}'
    assert m.carve(schema, schema.find(b'"tool_use"'), False) is None
    done = b'{"stop_reason": "tool_use"}'
    assert m.carve(done, done.find(b'"tool_use"'), False) is None

def test_command_of():
    assert m.command_of('{"command": ["bash", "-lc", "sleep 9"]}') == "sleep 9"
    assert m.command_of('{"cmd": "ls -l"}') == "ls -l"
    assert m.command_of('{"path": "/x"}') is None
    assert m.command_of("not json") is None

def freed(obj, at=64):
    """The message as free() leaves it: first 16 bytes replaced by two pointers."""
    raw = json.dumps(obj, separators=(",", ":")).encode()
    return b"\x01" * at + b"\x20\x0d\x00\x7c\x3a\x72\x00\x00" * 2 + raw[16:] + b"\x00tail"

RESULT = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "record"}], "isError": False}}
ERROR = {"jsonrpc": "2.0", "id": 2, "error": {"code": -32602, "message": "no"}}
ASK = {"method": "tools/call", "params": {"name": "read", "arguments": {"p": 1}}, "jsonrpc": "2.0", "id": 1}

def rebuilt(data, base=0):
    return [m.repair(data, data.find(n), n, base) for n in m.HEADS if n in data]

def test_repair_puts_back_exactly_what_free_took():
    for obj in (RESULT, ERROR, ASK):
        assert rebuilt(freed(obj)) == [(64, obj)]
    assert all(len(h) == m.LOST for h in m.HEADS.values())

def test_repair_refuses():
    assert rebuilt(freed(RESULT, at=60)) == [None]  # no block can start there
    whole = b"\x00" * 64 + json.dumps(RESULT, separators=(",", ":")).encode()
    assert rebuilt(whole) == [None]  # undamaged: carve() reads it
    cut = freed(RESULT)[:-20] + b"\x00"
    assert rebuilt(cut) == [None]  # the end is gone too
