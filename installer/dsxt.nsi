; dsxt.nsi - the Windows installer of dsx-translator (dsxt). Built by installer/build_installer.py:
;   makensis /DVERSION=<version> /DSTAGE=<staged files> /DOUTFILE=<setup exe> dsxt.nsi
; STAGE holds python\ (the embeddable Python with every package in Lib\site-packages, and tkinter), bin\ (launchers),
; docs\, examples\. Per machine, as phnt's: an administrator installs it in C:\Program Files\dsxt for every account;
; dsxt and dsxt-mcp on the machine's PATH (every account, SSH logins); the Start menu for every account (dsxt session:
; the bridge in a window; dsxt PowerShell, the guides; Uninstall for administrators only); optionally the session at
; log-in. Each account keeps
; its own profile and results (~\dsxt, ~\dsxt_runs). Python does the rest (dsx_translator.winsetup): checks,
; precompiling, PATH, connect.txt. The Claude app runs on another computer and starts dsxt-mcp here over SSH.
; phnt's installer (phenom_translator/installer/phnt.nsi) is the model. From 2026.12.09.18 dsxt is a labt translator:
; the session's port (8873, TCP) is opened in the firewall for users' chats (an optional section), and a facility
; folder (C:\ProgramData\dsxt, made by `dsxt admin init`) is kept on uninstall.

Unicode true
SetCompressor /SOLID lzma
ManifestDPIAware true

!ifndef VERSION
  !error "VERSION is not defined: build with installer/build_installer.py"
!endif
!ifndef STAGE
  !error "STAGE is not defined: build with installer/build_installer.py"
!endif
!ifndef OUTFILE
  !define OUTFILE "dsxt-setup-${VERSION}.exe"
!endif
!ifdef NSIS_WIN32_MAKENSIS
  !define STAGEFILES "${STAGE}\*"
!else
  !define STAGEFILES "${STAGE}/*"
!endif

!define APPNAME "dsx-translator (dsxt)"
!define PUBLISHER "Nicola Ferralis"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\dsxt"
!define PY "$INSTDIR\python\python.exe"

Name "${APPNAME} ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$PROGRAMFILES64\dsxt"
InstallDirRegKey HKLM "Software\dsxt" "InstallDir"
RequestExecutionLevel admin
BrandingText "${APPNAME} ${VERSION}"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "${VERSION}"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "${APPNAME} installer"
VIAddVersionKey "CompanyName" "${PUBLISHER}"
VIAddVersionKey "LegalCopyright" "MIT license"

!include "MUI2.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
!include "Sections.nsh"

!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "${APPNAME} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "This installs dsxt for every account on this PC: LLM apps run studies on the Olympus / Evident DSX1000 through DSX-BSW's user interface, with every setting read back and checked.$\r$\n$\r$\nIt goes to C:\Program Files\dsxt, with its own Python and every package. Each account keeps its own profile and results. DSX-BSW can stay open.$\r$\n$\r$\ndsxt's running processes are ended for the update (a running request is stopped cleanly first, and DSX-BSW's set-up put back)."
!define MUI_FINISHPAGE_TITLE "dsxt is installed"
!define MUI_FINISHPAGE_TEXT "Next steps:$\r$\n$\r$\n1. Start > dsxt > dsxt session, in the account where DSX-BSW runs (or tick 'the session at log-in'): its window runs the bridge.$\r$\n2. The Claude app on another computer: connect.txt has its entry (dsxt-mcp over SSH).$\r$\n3. A first look: Start > dsxt > dsxt PowerShell, then dsxt instrument status --line."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Show how to connect from another computer"
!define MUI_FINISHPAGE_RUN_FUNCTION OpenConnect
!define MUI_FINISHPAGE_SHOWREADME ""
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Show the installation guide"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION OpenGuide
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED

!define MUI_CUSTOMFUNCTION_ABORT DsxtAbort
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; ------------------------------------------------------------------------------------------------ helpers

; Opens a file through Explorer, a process of its own (ls6t, 2026-11-23: ExecShell from the installer, which exits
; right after, showed nothing)
!macro OpenWithExplorer path
  ${If} ${FileExists} "${path}"
    Exec '"$WINDIR\explorer.exe" "${path}"'
  ${EndIf}
!macroend

Function OpenGuide
  !insertmacro OpenWithExplorer "$INSTDIR\docs\INSTALL.html"
FunctionEnd

Function OpenConnect
  ${If} ${FileExists} "$INSTDIR\connect.txt"
    Exec '"$WINDIR\notepad.exe" "$INSTDIR\connect.txt"'
  ${EndIf}
FunctionEnd

; Shortcuts only administrators see: their permissions without Users (well-known SIDs: any Windows language)
!macro AdminsOnly LNK
  nsExec::Exec 'icacls "${LNK}" /inheritance:r /grant:r *S-1-5-32-544:F *S-1-5-18:F'
  Pop $0
!macroend

; dsxt's own processes end first (dsxt-end.ps1: a running request gets STOP and up to 60 s to stop and restore; then
; the bridge, the MCP servers the Claude app started over SSH, the windows at the PC from this folder end)
!macro EndDsxt
  ${If} ${FileExists} "$INSTDIR\python\python.exe"
    InitPluginsDir
    File "/oname=$PLUGINSDIR\dsxt-end.ps1" "dsxt-end.ps1"
    DetailPrint "Ending dsxt's running processes (a running request is stopped cleanly first)"
    nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\dsxt-end.ps1" -InstDir "$INSTDIR"'
    Pop $0
    DetailPrint "dsxt-end.ps1: exit code $0 (0: none left)"
  ${EndIf}
!macroend

; python.exe still in use after that: its files cannot be replaced. $2 = "1" while it is.
!macro DsxtLocked
  StrCpy $2 "0"
  ${If} ${FileExists} "$INSTDIR\python\python.exe"
    ClearErrors
    FileOpen $0 "$INSTDIR\python\python.exe" a
    ${If} ${Errors}
      StrCpy $2 "1"
    ${Else}
      FileClose $0
    ${EndIf}
  ${EndIf}
!macroend

; Up to 15 s of grace; still in use (processes this account cannot end, such as those Windows' SSH server started
; elevated): offer to run dsxt-end.ps1 again as an administrator (not in a silent install), then the Retry question.
!macro WaitUnlocked
  StrCpy $1 0
  ${Do}
    !insertmacro DsxtLocked
    ${If} $2 == "0"
    ${OrIf} $1 > 30
      ${ExitDo}
    ${EndIf}
    IntOp $1 $1 + 1
    Sleep 500
  ${Loop}
  ${If} $2 == "1"
  ${AndIfNot} ${Silent}
    MessageBox MB_YESNO|MB_ICONQUESTION "dsxt is still running from $INSTDIR in processes this Windows account cannot end: most likely the Claude app's connection over SSH, which Windows runs with administrator rights.$\r$\n$\r$\nEnd them as an administrator now? (Windows asks for permission.)" IDNO dsxt_no_elevate
    DetailPrint "Ending dsxt's processes as an administrator"
    ExecShellWait "runas" "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" '-NoProfile -ExecutionPolicy Bypass -File "$PLUGINSDIR\dsxt-end.ps1" -InstDir "$INSTDIR" -RunnerWaitS 10' SW_SHOWMINIMIZED
    StrCpy $1 0
    ${Do}
      !insertmacro DsxtLocked
      ${If} $2 == "0"
      ${OrIf} $1 > 20
        ${ExitDo}
      ${EndIf}
      IntOp $1 $1 + 1
      Sleep 500
    ${Loop}
    dsxt_no_elevate:
  ${EndIf}
  ${Do}
    !insertmacro DsxtLocked
    ${If} $2 == "0"
      ${ExitDo}
    ${EndIf}
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "A dsxt process from $INSTDIR could not be ended (another Windows user's, or one with administrator rights).$\r$\n$\r$\nEnd it (Task Manager, Details: python.exe from $INSTDIR\python), then press Retry." /SD IDCANCEL IDRETRY +2
    Abort "dsxt is still running: nothing was changed."
  ${Loop}
!macroend

; The previous version's folder moved aside, not deleted in place (phnt, 2026-12-02: a file deleted while something
; still has it open stays "delete pending" and the new one cannot be written); the old ones are deleted afterwards,
; and what cannot be yet at the next installation.
!macro MoveAside NAME
  ${If} ${FileExists} "$INSTDIR\${NAME}\*.*"
    StrCpy $1 0
    ${Do}
      ClearErrors
      Rename "$INSTDIR\${NAME}" "$INSTDIR\.old\${NAME}-$3"
      ${IfNot} ${Errors}
        ${ExitDo}
      ${EndIf}
      IntOp $1 $1 + 1
      ${If} $1 == 4
      ${OrIf} $1 == 12
        !insertmacro EndDsxt                       ; a dsxt started again meanwhile (the Claude app reconnecting)
      ${EndIf}
      ${If} $1 > 20
        DetailPrint "${NAME} could not be moved aside: deleted in place"
        RMDir /r "$INSTDIR\${NAME}"
        ${ExitDo}
      ${EndIf}
      Sleep 500
    ${Loop}
  ${EndIf}
!macroend

; While the files are replaced, dsxt-installing in the folder: a dsxt started meanwhile ends at once, on importing the
; package (dsx_translator/__init__.py). Removed when the files are in, and if the installation fails or is cancelled;
; ignored when older than 15 minutes.
Function RemoveMarker
  Delete "$INSTDIR\dsxt-installing"
FunctionEnd

Function .onInstFailed
  Call RemoveMarker
FunctionEnd

Function DsxtAbort                                  ; MUI's own .onUserAbort calls it (MUI_CUSTOMFUNCTION_ABORT)
  Call RemoveMarker
FunctionEnd

; ------------------------------------------------------------------------------------------------ sections

Section "dsxt (required)" SecCore
  SectionIn RO
  CreateDirectory "$INSTDIR"
  FileOpen $0 "$INSTDIR\dsxt-installing" w
  FileWrite $0 "dsxt ${VERSION} is being installed$\r$\n"
  FileClose $0
  !insertmacro EndDsxt
  !insertmacro WaitUnlocked
  SetOutPath "$INSTDIR"
  DetailPrint "Moving the previous version's program files aside (profiles and results are kept)"
  RMDir /r "$INSTDIR\.old"
  CreateDirectory "$INSTDIR\.old"
  System::Call "kernel32::GetTickCount() i .r3"
  !insertmacro MoveAside python
  !insertmacro MoveAside bin
  !insertmacro MoveAside docs
  !insertmacro MoveAside examples
  File /r "${STAGEFILES}"
  Call RemoveMarker
  RMDir /r "$INSTDIR\.old"                         ; what is still held stays until the next installation
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKLM "Software\dsxt" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "Software\dsxt" "Version" "${VERSION}"
  WriteRegStr HKLM "${UNINSTKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKLM "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${UNINSTKEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKLM "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINSTKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKLM "${UNINSTKEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegStr HKLM "${UNINSTKEY}" "URLInfoAbout" "https://github.com/feranick/olympusDSX10_translator"
  WriteRegDWORD HKLM "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINSTKEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKLM "${UNINSTKEY}" "EstimatedSize" "$0"
SectionEnd

Section "Add dsxt to every account's PATH" SecPath
SectionEnd

Section "Start menu for every account" SecMenu
  CreateDirectory "$SMPROGRAMS\dsxt"
  Delete "$SMPROGRAMS\dsxt\dsxt bridge.lnk"            ; before 2026.12.09.7: the bridge in a console
  CreateShortcut "$SMPROGRAMS\dsxt\dsxt session.lnk" "$INSTDIR\python\pythonw.exe" "-m dsx_translator.cli session" \
    "$INSTDIR\python\pythonw.exe" 0
  CreateShortcut "$SMPROGRAMS\dsxt\dsxt PowerShell.lnk" "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" \
    '-NoExit -NoLogo -ExecutionPolicy Bypass -File "$INSTDIR\bin\dsxt-shell.ps1"' "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" 0
  CreateShortcut "$SMPROGRAMS\dsxt\dsxt guides.lnk" "$INSTDIR\docs"
  CreateShortcut "$SMPROGRAMS\dsxt\Connect from another computer (SSH).lnk" "$INSTDIR\connect.txt"
  CreateShortcut "$SMPROGRAMS\dsxt\Uninstall dsxt.lnk" "$INSTDIR\uninstall.exe"
  !insertmacro AdminsOnly "$SMPROGRAMS\dsxt\Uninstall dsxt.lnk"
SectionEnd

; The session on the common desktop (Public Desktop: SetShellVarContext all, in .onInit), so every account that logs
; on finds it there (Nicola, 2026-12-15; as labt 2026.12.15.4's template). The uninstaller removes it.
Section "Session on every account's desktop" SecDesktop
  CreateShortcut "$DESKTOP\dsxt session.lnk" "$INSTDIR\python\pythonw.exe" "-m dsx_translator.cli session" \
    "$INSTDIR\python\pythonw.exe" 0
SectionEnd

; Unticked by default: the session then starts at every log-in of every account, minimized, in that account's desktop
; session (where DSX-BSW runs); its bridge waits for DSX-BSW if it is not running yet.
Section /o "Start the session at log-in (every account)" SecLogin
  Delete "$SMSTARTUP\dsxt bridge.lnk"
  CreateShortcut "$SMSTARTUP\dsxt session.lnk" "$INSTDIR\python\pythonw.exe" "-m dsx_translator.cli session --minimized" \
    "$INSTDIR\python\pythonw.exe" 0 SW_SHOWMINIMIZED
SectionEnd

; The facility session (labt): users' chats reach the session's HTTPS port from their own computers. On every network
; category: a rule for domain and private networks never applied on a PC whose network Windows calls Public (innot's
; tester, 2026-12-17). Tied to this setup's Python (pythonw.exe: the shortcuts; python.exe: `dsxt session` in its
; shell), whose earlier inbound rules go first: a Cancel on Windows' own question about it adds a block rule, which wins
; over an allow rule; a rule for the program keeps Windows from asking again. The same commands as labt's
; tls.firewall_commands (labt 2026.12.18.2; tests/test_installer.py checks that they agree).
Section "Open port 8873 for users' chats (facility PC)" SecFirewall
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name=all dir=in program="$INSTDIR\python\pythonw.exe"'
  Pop $0
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name=all dir=in program="$INSTDIR\python\python.exe"'
  Pop $0
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="dsxt session"'
  Pop $0
  nsExec::ExecToLog 'netsh advfirewall firewall add rule name="dsxt session" dir=in action=allow program="$INSTDIR\python\pythonw.exe" protocol=TCP localport=8873 profile=any'
  Pop $0
  nsExec::ExecToLog 'netsh advfirewall firewall add rule name="dsxt session" dir=in action=allow program="$INSTDIR\python\python.exe" protocol=TCP localport=8873 profile=any'
  Pop $0
SectionEnd

Section "-setup" SecSetup
  StrCpy $1 "--compile"
  ${If} ${SectionIsSelected} ${SecPath}
    StrCpy $1 "$1 --path"
  ${EndIf}
  DetailPrint "Setting up (checks, precompiling, PATH, connect.txt): a minute or two"
  nsExec::ExecToLog '"${PY}" -m dsx_translator.winsetup install $1'
  Pop $0
  ${If} $0 == "1"
    MessageBox MB_OK|MB_ICONSTOP "The setup check failed: see the details above and $INSTDIR\install.log." /SD IDOK
    Abort "Setup check failed"
  ${ElseIf} $0 == "2"
    MessageBox MB_OK|MB_ICONEXCLAMATION "dsxt is installed, with warnings: see the details above (also in $INSTDIR\install.log)." /SD IDOK
  ${ElseIf} $0 != "0"
    MessageBox MB_OK|MB_ICONSTOP "The setup step could not run ($0): see $INSTDIR\install.log." /SD IDOK
    Abort "Setup step failed"
  ${EndIf}
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecCore} "The dsxt commands, the session (the bridge in a window; on a facility PC, labt's session for users' chats), the admin page, the MCP server, a private Python with every package (numpy, tifffile, Pillow, comtypes, mcp, labt, Tk), the guides and examples."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecPath} "dsxt and dsxt-mcp for every account, also over SSH (the Claude app's entry is then simply dsxt-mcp)."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMenu} "Every account: dsxt session, dsxt PowerShell, the guides, Connect from another computer. Administrators only: Uninstall."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecFirewall} "A facility PC (dsxt admin init): the firewall lets users' chats reach dsxt session on TCP 8873 (every network: domain, private and public; this setup's Python only). Off: no one else can pair."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "dsxt session on the common desktop: every account that logs on to this PC sees it."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecLogin} "dsxt session starts minimized at every log-in, in the desktop where DSX-BSW runs. Off: start it from the Start menu when needed."
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "dsxt needs 64-bit Windows (10 or 11)." /SD IDOK
    Abort
  ${EndIf}
  SetShellVarContext all
  SetRegView 64
FunctionEnd

; ------------------------------------------------------------------------------------------------ uninstall

Function un.onInit
  SetShellVarContext all
  SetRegView 64
FunctionEnd

Section "Uninstall"
  !insertmacro EndDsxt
  !insertmacro WaitUnlocked
  ${If} ${FileExists} "${PY}"
    DetailPrint "Removing the PATH entry"
    nsExec::ExecToLog '"${PY}" -m dsx_translator.winsetup uninstall'
    Pop $0
  ${EndIf}
  RMDir /r "$SMPROGRAMS\dsxt"
  Delete "$DESKTOP\dsxt session.lnk"
  Delete "$SMSTARTUP\dsxt bridge.lnk"
  Delete "$SMSTARTUP\dsxt session.lnk"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\bin"
  RMDir /r "$INSTDIR\docs"
  RMDir /r "$INSTDIR\examples"
  RMDir /r "$INSTDIR\.old"
  Delete "$INSTDIR\dsxt-installing"
  Delete "$INSTDIR\install.log"
  Delete "$INSTDIR\connect.txt"
  Delete "$INSTDIR\VERSION.txt"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${UNINSTKEY}"
  DeleteRegKey HKLM "Software\dsxt"
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="dsxt session"'
  Pop $0
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name=all dir=in program="$INSTDIR\python\pythonw.exe"'
  Pop $0
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name=all dir=in program="$INSTDIR\python\python.exe"'
  Pop $0
  DetailPrint "Kept: every account's profile and results (~\dsxt, ~\dsxt_runs), and the facility folder (C:\ProgramData\dsxt) if there is one."
SectionEnd
