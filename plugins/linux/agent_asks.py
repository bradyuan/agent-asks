# Copyright 2026 Brad Yuan. Released under the Volatility Software License 1.0:
# https://www.volatilityfoundation.org/license/vsl-v1.0
"""What did the AI agent ask to do, and what does memory show happened next?

Recovers tool calls (requests an AI model made) from process memory, pairs each
one with its result, and looks for a live process running the requested command.
"""

import json
import logging
import re
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple

from volatility3.framework import exceptions, interfaces, renderers
from volatility3.framework.configuration import requirements
from volatility3.framework.layers import scanners
from volatility3.framework.objects import utility
from volatility3.framework.renderers import format_hints
from volatility3.plugins.linux import pslist

vollog = logging.getLogger(__name__)

MARKERS = (
    '"tool_use"',  # Anthropic Messages: request
    '"tool_result"',  # Anthropic Messages: result
    '"function_call"',  # OpenAI Responses: request
    '"function_call_output"',  # OpenAI Responses: result
    '"tool_calls"',  # OpenAI Chat Completions: request
    '"tool_call_id"',  # OpenAI Chat Completions: result
    '"jsonrpc"',  # Model Context Protocol: both
)
# V8 stores a string as UTF-16 when any character falls outside Latin-1
NEEDLES = [m.encode() for m in MARKERS] + [m.encode("utf-16-le") for m in MARKERS]

# glibc's free() writes two list pointers over the first 16 bytes of a block and
# leaves the rest. For an MCP message sent as its own line, those 16 bytes are
# fixed text, so they can be put back: needle that survives -> the text lost.
LOST = 16
HEADS = {
    b'"result":{"content":': b'{"jsonrpc":"2.0"',
    b'"error":{"code":': b'{"jsonrpc":"2.0"',
    b'/call","params":{': b'{"method":"tools',
}

WINDOW = 64 * 1024
MAX_BRACES = 48
_decoder = json.JSONDecoder()


class Call(NamedTuple):
    protocol: str
    call_id: str
    tool: str
    arguments: str


class Result(NamedTuple):
    protocol: str
    call_id: str
    error: Optional[bool]  # None: this protocol has no error field
    text: str


def _dump(value: Any) -> str:
    if isinstance(value, str):
        try:  # OpenAI formats carry the arguments as JSON inside a string
            value = json.loads(value)
        except ValueError:
            return value
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def classify(obj: Any) -> Tuple[List[Call], List[Result]]:
    """Reads one JSON object as a tool call or a tool result, if it is one."""
    calls: List[Call] = []
    results: List[Result] = []
    if not isinstance(obj, dict):
        return calls, results
    kind = obj.get("type")
    name = obj.get("name")

    if kind == "tool_use" and isinstance(obj.get("id"), str) and isinstance(name, str):
        # A streamed call starts with an empty input; the full one comes later
        calls.append(Call("anthropic", obj["id"], name, _dump(obj.get("input", {}))))
    elif kind == "tool_result" and isinstance(obj.get("tool_use_id"), str):
        results.append(
            Result(
                "anthropic",
                obj["tool_use_id"],
                bool(obj.get("is_error", False)),
                _dump(obj.get("content", "")),
            )
        )
    elif kind == "function_call" and isinstance(obj.get("call_id"), str):
        if isinstance(name, str):
            calls.append(
                Call("openai", obj["call_id"], name, _dump(obj.get("arguments", "")))
            )
    elif kind == "function_call_output" and isinstance(obj.get("call_id"), str):
        results.append(
            Result("openai", obj["call_id"], None, _dump(obj.get("output", "")))
        )
    elif isinstance(obj.get("tool_calls"), list):
        for item in obj["tool_calls"]:
            function = item.get("function") if isinstance(item, dict) else None
            if (
                isinstance(function, dict)
                and isinstance(item.get("id"), str)
                and isinstance(function.get("name"), str)
            ):
                calls.append(
                    Call(
                        "openai-chat",
                        item["id"],
                        function["name"],
                        _dump(function.get("arguments", "")),
                    )
                )
    elif obj.get("role") == "tool" and isinstance(obj.get("tool_call_id"), str):
        results.append(
            Result(
                "openai-chat", obj["tool_call_id"], None, _dump(obj.get("content", ""))
            )
        )
    elif obj.get("jsonrpc") == "2.0" and isinstance(obj.get("id"), (int, str)):
        call_id = str(obj["id"])
        params = obj.get("params")
        if obj.get("method") == "tools/call" and isinstance(params, dict):
            if isinstance(params.get("name"), str):
                calls.append(
                    Call(
                        "mcp",
                        call_id,
                        params["name"],
                        _dump(params.get("arguments") or {}),
                    )
                )
        elif "error" in obj:
            results.append(Result("mcp", call_id, True, _dump(obj["error"])))
        elif isinstance(obj.get("result"), dict) and "content" in obj["result"]:
            answer = obj["result"]
            results.append(
                Result(
                    "mcp",
                    call_id,
                    bool(answer.get("isError", False)),
                    _dump(answer["content"]),
                )
            )
    return calls, results


def carve(data: bytes, hit: int, wide: bool) -> Optional[Tuple[int, dict]]:
    """Finds the smallest JSON object around data[hit] that classify() accepts.

    Returns its offset in data and the object, or None when it is damaged."""
    encoding = "utf-16-le" if wide else "utf-8"
    brace = "{".encode(encoding)
    zero = b"\x00\x00" if wide else b"\x00"

    # Cut at the first NUL character after the marker
    end = hit
    while True:
        end = data.find(zero, end)
        if end < 0:
            end = len(data)
            break
        if not wide or (end - hit) % 2 == 0:
            break
        end += 1

    start = hit
    for _ in range(MAX_BRACES):
        start = data.rfind(brace, 0, start)
        if start < 0:
            return None
        if wide and (hit - start) % 2:
            start += 1
            continue
        if zero[:1] not in data[start:hit] or wide:
            text = data[start:end].decode(encoding, errors="replace")
            try:
                obj, length = _decoder.raw_decode(text)
            except (ValueError, RecursionError):
                continue
            if start + len(text[:length].encode(encoding, "replace")) <= hit:
                continue  # ended before the marker, so it does not contain it
            calls, results = classify(obj)
            if calls or results:
                return start, obj
        else:
            return None
    return None


def repair(data: bytes, hit: int, needle: bytes, base: int) -> Optional[Tuple[int, dict]]:
    """Rebuilds an MCP message whose first 16 bytes were overwritten by free().

    Accepts it only where a freed block could start (16-byte aligned address) and
    only when the rest of the message is still valid JSON."""
    head = HEADS[needle]
    if needle.startswith(b"/call"):
        rest = hit
    else:  # the request ID sits between the lost text and the needle
        rest = data.rfind(b',"id":', max(0, hit - 128), hit)
    start = rest - LOST
    if rest < 0 or start < 0 or (base + start) % LOST or data[start:rest] == head:
        return None
    end = data.find(b"\x00", rest)
    text = (head + data[rest : end if end >= 0 else len(data)]).decode("utf-8", "replace")
    try:
        obj, _ = _decoder.raw_decode(text)
    except (ValueError, RecursionError):
        return None
    calls, results = classify(obj)
    return (start, obj) if calls or results else None


def command_of(arguments: str) -> Optional[str]:
    """Pulls the shell command out of a call's arguments, if it has one."""
    try:
        parsed = json.loads(arguments)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    for key in ("command", "cmd", "script"):
        value = parsed.get(key)
        if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
            return value[-1] if len(value) > 2 and value[1] in ("-c", "-lc") else " ".join(value)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


class AgentAsks(interfaces.plugins.PluginInterface):
    """Recovers AI agents' tool calls and what became of each one."""

    _required_framework_version = (2, 13, 0)
    _version = (1, 0, 0)

    @classmethod
    def get_requirements(cls) -> List[interfaces.configuration.RequirementInterface]:
        return [
            requirements.ModuleRequirement(
                name="kernel",
                description="Linux kernel",
                architectures=["Intel32", "Intel64"],
            ),
            requirements.VersionRequirement(
                name="pslist", component=pslist.PsList, version=(4, 0, 0)
            ),
            requirements.VersionRequirement(
                name="multistringscanner",
                component=scanners.MultiStringScanner,
                version=(1, 0, 0),
            ),
            requirements.ListRequirement(
                name="pid",
                description="Only read these process IDs",
                element_type=int,
                optional=True,
            ),
            requirements.StringRequirement(
                name="match",
                description="Only show calls whose tool or arguments match this regex",
                optional=True,
            ),
            requirements.BooleanRequirement(
                name="no-repair",
                description="Skip messages whose first 16 bytes were lost to free()",
                optional=True,
                default=False,
            ),
        ]

    @staticmethod
    def _command_line(context, task) -> str:
        try:
            layer_name = task.add_process_layer()
            if not layer_name:
                return ""
            size = int(task.mm.arg_end - task.mm.arg_start)
            if not 0 < size <= 65536:
                return ""
            raw = context.layers[layer_name].read(int(task.mm.arg_start), size, pad=True)
        except (exceptions.InvalidAddressException, AttributeError):
            return ""
        return raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()

    @classmethod
    def scan_task(
        cls, context: interfaces.context.ContextInterface, task
    ) -> Iterable[Tuple[int, dict, bool]]:
        """Yields (virtual address, JSON object, repaired) for each message."""
        try:
            layer_name = task.add_process_layer()
        except exceptions.InvalidAddressException:
            return
        if not layer_name:
            return
        layer = context.layers[layer_name]
        seen = set()
        for hit, needle in layer.scan(
            context=context,
            scanner=scanners.MultiStringScanner(NEEDLES + list(HEADS)),
            sections=list(task.get_process_memory_sections()),
        ):
            base = max(0, hit - WINDOW)
            data = layer.read(base, 2 * WINDOW, pad=True)
            rebuilt = needle in HEADS
            if rebuilt:
                found = repair(data, hit - base, needle, base)
            else:
                found = carve(data, hit - base, needle[1:2] == b"\x00")
            if found is None:
                vollog.debug(f"No whole message around {hit:#x}")
            elif base + found[0] not in seen:
                seen.add(base + found[0])
                yield base + found[0], found[1], rebuilt

    def _generator(self):
        kernel = self.config["kernel"]
        match = re.compile(self.config["match"]) if self.config.get("match") else None
        tasks = list(pslist.PsList.list_tasks(self.context, kernel))
        parents: Dict[int, int] = {}
        lines: Dict[int, str] = {}
        for task in tasks:
            pid = int(task.tgid)
            try:
                parents[pid] = int(task.real_parent.tgid)
            except exceptions.InvalidAddressException:
                pass
            lines[pid] = self._command_line(self.context, task)

        def running(agent: int, command: str) -> Optional[int]:
            """A live descendant of the agent whose command line has the command."""
            for pid, line in lines.items():
                if pid != agent and command in line:
                    above, hops = parents.get(pid), 0
                    while above and hops < 64:
                        if above == agent:
                            return pid
                        above, hops = parents.get(above), hops + 1
            return None

        wanted = self.config.get("pid") or None
        for count, task in enumerate(tasks):
            pid = int(task.tgid)
            self._progress_callback(100 * count / len(tasks), "Reading agent messages")
            if wanted and pid not in wanted:
                continue
            calls: Dict[Call, List[int]] = {}
            results: Dict[Tuple[str, str], Result] = {}
            whole = set()  # requests and results seen at least once undamaged
            for address, obj, rebuilt in self.scan_task(self.context, task):
                if rebuilt and self.config.get("no-repair"):
                    continue
                new_calls, new_results = classify(obj)
                if not rebuilt:
                    whole.update(new_calls + new_results)
                for call in new_calls:
                    calls.setdefault(call, []).append(address)
                for result in new_results:
                    key = (result.protocol, result.call_id)
                    if not (rebuilt and key in results):  # prefer an undamaged copy
                        results[key] = result

            # A stream announces a call with empty arguments before the full one
            full = {(c.protocol, c.call_id) for c in calls if c.arguments not in ("{}", "")}
            for call, addresses in calls.items():
                if call.arguments in ("{}", "") and (call.protocol, call.call_id) in full:
                    continue
                if match and not match.search(f"{call.tool} {call.arguments}"):
                    continue
                result = results.get((call.protocol, call.call_id))
                if result is None:
                    state = "NO RESULT"
                elif result.error:
                    state = "ERROR"
                else:
                    state = "RETURNED"
                fixed = [
                    name
                    for name, item in (("request", call), ("result", result))
                    if item is not None and item not in whole
                ]
                command = command_of(call.arguments)
                live = running(pid, command) if command else None
                yield 0, (
                    pid,
                    utility.array_to_string(task.comm),
                    call.protocol,
                    call.call_id,
                    call.tool,
                    call.arguments,
                    state,
                    live if live is not None else renderers.NotAvailableValue(),
                    result.text if result else renderers.NotAvailableValue(),
                    len(addresses),
                    format_hints.Hex(min(addresses)),
                    "+".join(fixed) or renderers.NotAvailableValue(),
                )

    def run(self) -> renderers.TreeGrid:
        return renderers.TreeGrid(
            [
                ("PID", int),
                ("Process", str),
                ("Protocol", str),
                ("Call ID", str),
                ("Tool", str),
                ("Asked", str),
                ("Outcome", str),
                ("Live PID", int),
                ("Answer", str),
                ("Copies", int),
                ("Address", format_hints.Hex),
                ("Repaired", str),
            ],
            self._generator(),
        )
