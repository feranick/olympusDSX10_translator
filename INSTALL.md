# Installing dsxt

dsxt runs on the Windows PC of the Olympus / Evident DSX1000, next to DSX-BSW. The Claude app runs on another
computer (a Mac) and starts dsxt's MCP server on the instrument PC over SSH
([From another computer, over SSH](#from-another-computer-over-ssh)).

## The installer (recommended)

`dsxt-setup-<version>.exe` installs dsxt **for every account on the PC**. An administrator runs it. It needs no
network: it carries its own Python with every package (numpy, scipy, scikit-image, tifffile, Pillow, comtypes, the
MCP SDK, Tk for the windows at the PC).

1. **Get it** from the repository's *Releases* page (built for every version tag, see
   [Building the installer](#building-the-installer)) and copy it to the instrument PC.
2. **Quit the Claude app** on your other computer (a running dsxt is ended for the update anyway: a running request
   is stopped between steps and DSX-BSW's set-up put back first). DSX-BSW can stay open.
3. **Run it** and accept Windows' administrator prompt. It is not code-signed, so SmartScreen may say *"Windows
   protected your PC"*: *More info > Run anyway*.
4. **Choose** (all but the last are on):
   - *Add dsxt to every account's PATH*: `dsxt` and `dsxt-mcp` in every terminal and over SSH;
   - *Start menu for every account*: **dsxt bridge**, **dsxt PowerShell**, the guides, *Connect from another
     computer*; *Uninstall* for administrators only;
   - *Start the bridge at log-in (every account)*: off by default. On, the bridge starts minimized at each log-in,
     in the desktop session where DSX-BSW runs.
5. **At the end** it checks that every package loads, that the MCP server starts and that Tk works, precompiles,
   and writes `C:\Program Files\dsxt\connect.txt` (the Claude app's entry). Its log: `C:\Program Files\dsxt\install.log`.

Then, in the account where DSX-BSW runs: **Start > dsxt > dsxt bridge**, and `dsxt instrument status --line` in
*dsxt PowerShell*. Each account keeps its own profile and results (`%USERPROFILE%\dsxt`, `%USERPROFILE%\dsxt_runs`);
the installer and the uninstaller never touch them.

**Updating**: run the newer setup the same way. It ends dsxt's processes first (the bridge, the MCP servers the Claude
app started over SSH, the windows at the PC); a dsxt started while the files are replaced ends at once. If Windows
ran some of them with administrator rights (over SSH, for an administrator account), the setup offers to end them as
an administrator. Then start the bridge again.

**Uninstalling**: *Settings > Apps*, or Start > dsxt > Uninstall dsxt. The program files, the Start menu, the PATH
entry and the log-in shortcut go; every account's profile and results stay.

**A pip install before** (`pip install -e ".[mcp]"` in a clone): uninstall it first (`python -m pip uninstall
dsx-translator`) so that `dsxt` on the PATH is the installed one; the profile and results are the same files and stay.

## From another computer, over SSH

On the PC: *Settings > System > Optional features > OpenSSH Server*, started and set to Automatic; your Mac's public
key in `C:\Users\<user>\.ssh\authorized_keys` (for an administrator account:
`C:\ProgramData\ssh\administrators_authorized_keys`). Then the entry from `connect.txt` goes in the Claude app's MCP
settings on the Mac:

```json
{"mcpServers": {"dsxt": {"command": "ssh", "args": ["-T", "-x", "-o", "BatchMode=yes", "<user>@<pc>", "dsxt-mcp"]}}}
```

The bridge must run at the PC (Start > dsxt > dsxt bridge, or at log-in): an SSH session cannot reach DSX-BSW's
window, only the bridge's files.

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
pip install -e ".[mcp,test]"
DSXT_MODE=sim dsxt bridge &                         # the simulator
DSXT_MODE=sim dsxt instrument status --line
pytest
```
