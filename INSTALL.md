# Installing dsxt

dsxt runs on the Windows PC of the Olympus / Evident DSX1000, next to DSX-BSW. The Claude app runs on another
computer (a Mac) and starts dsxt's MCP server on the instrument PC over SSH
([From another computer, over SSH](#from-another-computer-over-ssh)).

## The installer (recommended)

`dsxt-setup-<version>.exe` installs dsxt **for every account on the PC**. An administrator runs it. It needs no
network: it carries its own Python with every package (numpy, tifffile, Pillow, comtypes, the
MCP SDK, Tk for the windows at the PC).

1. **Get it** from the repository's *Releases* page (built for every version tag, see
   [Building the installer](#building-the-installer)) and copy it to the instrument PC.
2. **The Claude app can stay open** on your other computer: the setup ends dsxt-mcp (the MCP server it started over
   SSH) and a running request (stopped between steps, DSX-BSW's set-up put back first). DSX-BSW can stay open.
3. **Run it** and accept Windows' administrator prompt. It is not code-signed, so SmartScreen may say *"Windows
   protected your PC"*: *More info > Run anyway*.
4. **Choose** (all but the last are on):
   - *Add dsxt to every account's PATH*: `dsxt` and `dsxt-mcp` in every terminal and over SSH;
   - *Start menu for every account*: **dsxt session**, **dsxt PowerShell**, the guides, *Connect from another
     computer*; *Uninstall* for administrators only;
   - *Session on every account's desktop*: **dsxt session** on the common desktop, so every account that logs on
     sees it;
   - *Start the session at log-in (every account)*: off by default. On, dsxt session starts minimized at each
     log-in, in the desktop session where DSX-BSW runs.
5. **At the end** it checks that every package loads, that the MCP server starts and that Tk works, precompiles,
   and writes `C:\Program Files\dsxt\connect.txt` (the Claude app's entry). Its log: `C:\Program Files\dsxt\install.log`.

Then, in the account where DSX-BSW runs: **Start > dsxt > dsxt session**, and `dsxt instrument status --line` in
*dsxt PowerShell*.

**dsxt session** is the bridge in a window, with no console: it shows the bridge (idle, or the verb it is answering),
DSX-BSW (found, its version, minimized, Remote Desktop), the request running with a **STOP** button (as `dsxt
cancel`), and the last steps; **End session** (or closing the window) stops the bridge, asking first when a request
runs. Only one runs at a time: starting it again brings the running one to the front. `dsxt bridge` in a console
still works, for tests and diagnosis. Each account keeps its own profile and results (`%USERPROFILE%\dsxt`, `%USERPROFILE%\dsxt_runs`);
the installer and the uninstaller never touch them.

**Updating**: run the newer setup the same way. It ends dsxt's processes first (the bridge, the MCP servers the Claude
app started over SSH, the windows at the PC); a dsxt started while the files are replaced ends at once. If Windows
ran some of them with administrator rights (over SSH, for an administrator account), the setup offers to end them as
an administrator. Then start dsxt session again, and in the Claude app reconnect the dsxt connector (its MCP server
was ended; the app itself is not). This is why updates go through the setup and not pip: pip cannot replace files a
running dsxt-mcp holds open (numpy's compiled modules), and it cannot end that process.

**Uninstalling**: *Settings > Apps*, or Start > dsxt > Uninstall dsxt. The program files, the Start menu, the PATH
entry and the log-in shortcut go; every account's profile and results stay.

**From a pip install to the installer** (`pip install -e ".[mcp]"` in a clone, on the system Python):
1. End what runs from it: the bridge's PowerShell window (Ctrl+C), and quit the Claude app on the Mac this last time
   (pip's files are held open by its dsxt-mcp). Before .8 a dsxt-mcp could outlive its connection: end any left
   (an administrator PowerShell): `Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'dsxt*' -or
   $_.CommandLine -match 'dsx_translator' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }`.
2. `python -m pip uninstall dsx-translator` (the dependencies can stay; the installer has its own).
3. Run `dsxt-setup-<version>.exe` from the release; then Start > dsxt > dsxt session.
4. The Claude app's entry: `dsxt-mcp` over SSH, as in `connect.txt` (the installed one, on the machine's PATH). An
   entry that named the system Python (`python -m dsx_translator.mcp_server`) must change.
The profile and results are the same files and stay. From then on, updates are the setup (above).

## From another computer, over SSH

On the PC: *Settings > System > Optional features > OpenSSH Server*, started and set to Automatic; your Mac's public
key in `C:\Users\<user>\.ssh\authorized_keys` (for an administrator account:
`C:\ProgramData\ssh\administrators_authorized_keys`). Then the entry from `connect.txt` goes in the Claude app's MCP
settings on the Mac:

```json
{"mcpServers": {"dsxt": {"command": "ssh", "args": ["-T", "-x", "-o", "BatchMode=yes", "<user>@<pc>", "dsxt-mcp"]}}}
```

The bridge must run at the PC (Start > dsxt > dsxt session, or at log-in): an SSH session cannot reach DSX-BSW's
window, only the bridge's files.

## A facility PC: users with their own chats (labt)

dsxt uses labt ([lab_translator](https://github.com/feranick/lab_translator)), as ls6t and phnt do, so that other
people can run the DSX from their own chats, each within the limits an admin sets. The installer carries it; nothing
changes until an admin makes the facility folder.

1. **Once, as an elevated Administrator** (PowerShell, *Run as administrator*): `dsxt admin init`. It makes
   `C:\ProgramData\dsxt` with this account's reviewed profile (users read it, cannot change it), the first policy
   (nobody allowed yet; you an admin), the session's certificate and the folders' permissions. From then on every
   account's dsxt works with it: one request at a time, whoever's (the lock is in its `live` folder), and a usage line
   per request and per session.
2. **The admin page**: `dsxt admin` (elevated, on the PC) or `dsxt admin --ssh <user>@<pc>` from your Mac (over SSH,
   nothing new listens on the PC). Allow accounts, the kinds each may run (`image`, `series`, `measure` at first: no
   Z moves until you allow `focus` and `efi`), and lower the limits: longest study and request, most images a request,
   farthest Z move. Usage per account, CSV.
3. **A user**, logged in at the PC: *Start > dsxt > dsxt session*. The window shows the line to pair a chat (address,
   code, fingerprint; also as a QR code), the DSX and the request with its go-ahead (Yes / No) and STOP. Their chat
   needs **labt-client** once, from labt's [releases](https://github.com/feranick/lab_translator/releases/latest):
   for most people the entry for any instrument (Claude desktop: `labt-client.mcpb`; other apps:
   `labt-client-setup.exe` or `install-labt-client.sh`), restarting the chat app once after the first pairing; for
   several instruments at once, the DSX's own entry, from **dsxt's** [releases](https://github.com/feranick/olympusDSX10_translator/releases/latest)
   (`labt-client-dsxt.mcpb`, `labt-client-dsxt-setup.exe`, `install-labt-client-dsxt.sh`; the session window names
   them). labt's
   [user's guide](https://github.com/feranick/lab_translator/blob/main/USER_GUIDE.md) has the details. They type the
   line in the chat; the chat pairs and runs studies within their limits, the refusals saying so and whom to ask.
4. **End session**: the chat loses access at once; a request that is running runs on, and dsxt keeps serving it (a
   small window with the request and STOP) until it has put DSX-BSW back. Leaving the PC: lock the screen, do not log
   off.
5. **The go-ahead in the chat** (optional): by default a Z move's go-ahead is answered only at the PC (the session
   window's Yes / No, or `dsxt confirm`). To let people answer it in their own chat as well, as an elevated
   Administrator: `dsxt profile set operator.chat_answers true` (`false` turns it off). It is the instrument's
   setting, for every account; each chat answers only its own account's request, and only with what the person
   typed (the chat shows the question word for word first). Turn it on only if whoever answers can see the stage, or
   trusts what the request will move.
6. **Your own SSH entry** (`dsxt-mcp`) stays the admin's way in. While someone else has a session its requests are
   refused, saying whose session it is: end it from the admin page first if you need the DSX.

The installer opens TCP port 8873 in Windows' firewall for the users' chats (the section "Open port 8873 for users'
chats"): on every network category (domain, private and public: a PC whose network Windows calls Public got no rule
before 2026.12.18.5), for this setup's Python only, after deleting any earlier inbound rule for it (a Cancel on
Windows' own question about pythonw.exe leaves a block rule that wins over the allow rule). The admin page's "For
users" says what still stops users' chats, with the commands that fix it. A university network may also need the port
open between the users' computers and the PC.

## Building the installer

`installer/build_installer.py` stages python.org's embeddable Python for 64-bit Windows, installs the package and its
dependencies into it as Windows wheels, adds Tk, the launchers, the guides and the examples, and runs NSIS on
`installer/dsxt.nsi`. It runs on macOS, Windows or Linux, with network access:

```bash
brew install makensis                    # macOS  (Windows: winget install NSIS.NSIS;  Linux: apt install nsis)
python3 installer/build_installer.py     # -> dist/dsxt-setup-<version>.exe and its .sha256
```

Built elsewhere than on Windows it has no Tk (no windows at the PC: the go-ahead is then `dsxt confirm`) unless
`--tk-from` names a Windows Python folder of the same version. `--no-nsis` stages the files only
(`build/installer/stage`); `--python 3.14.10` chooses the embeddable Python; `--sign "signtool sign /a /fd sha256
{file}"` signs the result if you have a code-signing certificate.

On GitHub, `.github/workflows/installer.yml` does this for every version tag on a clean Windows machine: it builds the
setup, installs it silently, checks it on the simulator (`DSXT_MODE=sim`: the bridge, a status, the examples, a
request), installs it again over a running bridge, uninstalls it, and attaches the setup to the tag's release.
*Actions > installer > Run workflow* builds one by hand. phnt's installer is the model.

## From source (developers)

```
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
python installer/labt.py install                    # labt, the pinned version, from its tag on GitHub
pip install -e ".[mcp,test]"
DSXT_MODE=sim dsxt bridge &                         # the simulator
DSXT_MODE=sim dsxt instrument status --line
pytest
```
