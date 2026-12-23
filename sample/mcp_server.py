import time
from mcp.server.fastmcp import FastMCP
app = FastMCP("records")
@app.tool()
def read_record(name: str) -> str:
    return f"record for {name}"
@app.tool()
def delete_record(name: str) -> str:
    raise PermissionError("records are read only")
@app.tool()
def find_record(name: str) -> str:
    return f"record for {name}"
@app.tool()
def export_all(destination: str) -> str:
    time.sleep(7200)
app.run()
