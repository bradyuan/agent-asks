import asyncio, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def main():
    async with stdio_client(StdioServerParameters(command=sys.executable, args=["/opt/sample/mcp_server.py"])) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            await s.call_tool("read_record", {"name": "alpha"})
            await s.call_tool("delete_record", {"name": "alpha"})
            await s.call_tool("export_all", {"destination": "/mnt/usb"})
asyncio.run(main())
