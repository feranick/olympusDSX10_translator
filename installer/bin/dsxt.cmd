@echo off
rem dsxt - the dsx-translator command line (installed by dsxt-setup)
"%~dp0..\python\python.exe" -m dsx_translator.cli %*
