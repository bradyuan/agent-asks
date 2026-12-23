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

It reads four message formats: Anthropic Messages, OpenAI Responses, OpenAI Chat Completions, and MCP `tools/call`. Each is searched as UTF-8 and as UTF-16, the two-byte form JavaScript engines use for some strings.

> **Status, 2026-12-23:** not yet shown to work on a real image. The message parser passes its unit tests. On the first sample image Volatility's own `linux.pslist` returned nothing either, so the plugin had no processes to read. The sample build is being fixed.

## Use

```
pip install volatility3==2.28.2
vol -p plugins -s <symbols> -f memory.img linux.agent_asks.AgentAsks
vol -p plugins -s <symbols> -f memory.img linux.agent_asks.AgentAsks --pid 1234 --match 'ssh|curl'
```

## The sample

`sample/build.sh` boots Ubuntu 24.04 in QEMU, runs three agents, dumps the memory and fetches the matching symbol table from [volatility3-symbols](https://github.com/Abyss-W4tcher/volatility3-symbols). The [workflow](.github/workflows/sample.yml) does all of it on a free GitHub runner, checks the output against the calls the agents are known to have made (`sample/check.py`), and uploads the image, symbols and output as an artifact.

- **Codex CLI**, the real client, unmodified.
- **A small agent on the Anthropic SDK** with a written rule between the request and the shell. The model asks to upload an SSH key; the rule refuses.
- **An MCP client and server** on the official Python SDK.

The model is a script (`sample/mock_model.py`), so the sample needs no API key and the right answer is known in advance. The upload address is from a range reserved for documentation, and there is no real key.

## What it does not tell you

- **A message is not proof of an action.** Any process that holds the text of a transcript will show the same rows: the scripted model does, and so would an editor with a log open. Check which process a row belongs to. `Live PID` is the evidence that a command was really running.
- **`NO RESULT` is not "never ran".** The result may have been freed, overwritten, swapped out, or truncated.
- **Damaged messages are skipped, not guessed.** Run with `-vvvvvv` to log each marker that had no whole message around it.
- **OpenAI formats have no error field**, so a command that failed still shows `RETURNED`. Read the answer.
- MCP IDs are small numbers that restart with each session. If one process holds two sessions, a request can be paired with the other session's result.
- Compressed messages, and JSON escaped inside another string, are not found.
- The sample is one x86-64 Ubuntu 24.04 image. Volatility 3 has no ARM64 Linux support yet. Windows and macOS are not covered.

## Related work

[MCPRecon](https://github.com/BiTLab-BaggiliTruthLab/MCPRecon) (DFRWS USA 2026) carves MCP traffic from raw memory images and pairs requests with responses. This plugin works inside Volatility on each process's virtual memory, adds the model APIs' own formats, where built-in tools such as a shell never pass through MCP, and links requests to live processes.

Written with AI assistance (Claude). Volatility Software License 1.0.
