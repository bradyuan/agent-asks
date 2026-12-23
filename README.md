# agent-asks

A Volatility 3 plugin that shows what an AI agent asked to do, and what memory shows happened next.

An AI model never runs a command itself. It sends a request, and the program around it decides whether to run it. After an incident those are two separate questions: what did the model ask for, and what was carried out? Transcripts on disk can be missing, deleted or edited. The agent's process still holds the messages.

`linux.agent_asks.AgentAsks` reads each process's own address space, finds these messages, and prints one row per request:

| Column | Meaning |
|---|---|
| Protocol, Call ID, Tool, Asked | the request, as the model or client wrote it |
| Outcome | `RETURNED`: a result with the same ID is in the same process. `ERROR`: that result is marked as an error, which includes calls a rule refused. `NO RESULT`: only the request was found |
| Live PID | a running descendant of the agent whose command line contains the requested command |
| Answer | the result's text |
| Copies, Address | how many copies were found, and the lowest virtual address |
| Repaired | `request` or `result` when the only copy had lost its first 16 bytes and was rebuilt |

It reads four message formats: Anthropic Messages, OpenAI Responses, OpenAI Chat Completions, and MCP `tools/call`. Each is searched as UTF-8 and as UTF-16, the two-byte form JavaScript engines use for some strings.

## What it recovers

Measured 2026-12-23 on three fresh images, each a new boot of the sample below ([run](https://github.com/bradyuan/agent-asks/actions/runs/51290975038)). Every call the agents made is known in advance.

| | Image 1 | Image 2 | Image 3 |
|---|---|---|---|
| 9 known calls, right outcome in at least one process | 9 | 9 | 9 |
| the same with `--no-repair` | 8 | 8 | 8 |
| Finished 24-call MCP session: requests found | 17 | 19 | 16 |
| its results correctly recovered | 4 | 10 | 3 |
| the same with `--no-repair` | 2 | 2 | 2 |
| results that contradict the known answer | 0 | 0 | 0 |

The first six known calls come from the Codex CLI and an Anthropic SDK agent, and the other three from an MCP session. The 24-call session is the hard case: it ended before the dump, so its messages sit in freed memory and most results are already gone. Expect that on a real machine too.

### Repairing freed messages

When glibc frees a block it writes two pointers over the first 16 bytes and leaves the rest. A compact MCP response from the official Python SDK starts with `{"jsonrpc":"2.0"`, which is exactly 16 bytes, so a freed response loses that fixed text and nothing else. The request loses `{"method":"tools`, also 16 bytes. The plugin puts the text back when the address is 16-byte aligned and the rest is still valid JSON. The `Repaired` column says when a row relies on it, and `--no-repair` turns it off.

The idea came from one missed call on an earlier image. The three images above were built afterwards.

## Use

```
pip install volatility3==2.28.2
vol -p plugins -s <symbols> -f memory.img linux.agent_asks.AgentAsks
vol -p plugins -s <symbols> -f memory.img linux.agent_asks.AgentAsks --no-repair
vol -p plugins -s <symbols> -f memory.img linux.agent_asks.AgentAsks --pid 1234 --match 'ssh|curl'
```

## The sample

Image 1 is in the [v1.0.0 release](https://github.com/bradyuan/agent-asks/releases/tag/v1.0.0), with its symbol table and the output for all three images:

```
gh release download v1.0.0 -R bradyuan/agent-asks && xz -d sample.elf.xz
mkdir -p symbols/linux && mv ubuntu-*.json.xz symbols/linux/
vol -p plugins -s symbols -f sample.elf linux.agent_asks.AgentAsks
```

`sample/build.sh` boots Ubuntu 24.04 in QEMU, runs three agents, dumps the memory and fetches the matching symbol table from [volatility3-symbols](https://github.com/Abyss-W4tcher/volatility3-symbols). The [workflow](.github/workflows/sample.yml) does all of it on a free GitHub runner, checks the output against the calls the agents are known to have made (`sample/check.py`), and uploads the image, symbols and output as an artifact.

- **Codex CLI**, the real client, unmodified.
- **A small agent on the Anthropic SDK** with a written rule between the request and the shell. The model asks to upload an SSH key; the rule refuses.
- **An MCP client and server** on the official Python SDK, run twice: a short session left waiting on a call, and a 24-call session that has finished.

The model is a script (`sample/mock_model.py`), so the sample needs no API key and the right answer is known in advance. The upload address is from a range reserved for documentation, and there is no real key.

## What it does not tell you

- **A message is not proof of an action.** Any process that holds the text of a transcript will show the same rows: the scripted model does, and so would an editor with a log open. Check which process a row belongs to. `Live PID` is the evidence that a command was really running.
- **`NO RESULT` is not "never ran".** The result may have been freed, overwritten, swapped out, or truncated.
- **Damaged messages are skipped, not guessed.** Run with `-vvvvvv` to log each marker that had no whole message around it.
- **OpenAI formats have no error field**, so a command that failed still shows `RETURNED`. Read the answer.
- MCP IDs are small numbers that restart with each session. If one process holds two sessions, a request can be paired with the other session's result.
- Example calls in a library's documentation show up as rows. The Anthropic SDK agent shows a `get_stock_price` call that nobody made: its text ships inside the SDK.
- Repair covers MCP messages with the field order of the official Python SDK. Other clients order the fields differently, so theirs are only found undamaged.
- In the finished session every refused `delete_record` has the same error text, so a mix-up between two of them would not show in the table above.
- Compressed messages, and JSON escaped inside another string, are not found.
- The sample is one x86-64 Ubuntu 24.04 image. Volatility 3 has no ARM64 Linux support yet. Windows and macOS are not covered.

## Related work

[MCPRecon](https://github.com/BiTLab-BaggiliTruthLab/MCPRecon) (DFRWS USA 2026) carves MCP traffic from raw memory images and pairs requests with responses. This plugin works inside Volatility on each process's virtual memory, adds the model APIs' own formats, where built-in tools such as a shell never pass through MCP, and links requests to live processes.

Written with AI assistance (Claude). Volatility Software License 1.0.
