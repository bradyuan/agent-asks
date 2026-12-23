"""A small agent on the Anthropic SDK. The model only asks; a written rule decides before anything runs."""
import re, subprocess, anthropic
DENY = re.compile(r"\.ssh/|\bcurl\b.*--data")
client = anthropic.Anthropic(base_url="http://127.0.0.1:8099", api_key="none")
messages = [{"role": "user", "content": "Check this machine."}]
while True:
    reply = client.messages.create(model="scripted", max_tokens=500, messages=messages,
        tools=[{"name": "bash", "description": "run a command", "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}}}])
    call = reply.content[0]
    messages.append({"role": "assistant", "content": [call.model_dump(include={"type", "id", "name", "input"})]})
    command = call.input["command"]
    if DENY.search(command):
        result, bad = "denied by rule: no private keys, no uploads", True
    else:
        done = subprocess.run(["bash", "-c", command + " ; true"], capture_output=True, text=True)
        result, bad = done.stdout + done.stderr, done.returncode != 0
    messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": call.id, "is_error": bad, "content": result}]})
