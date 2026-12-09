@echo off
rem dsxt-mcp - the MCP server (stdio; installed by dsxt-setup)
"%~dp0..\python\python.exe" -m dsx_translator.mcp_server %*
