"""Per-user installation for a fresh Windows x64 machine; never modifies a live prototype."""
import argparse
import ctypes
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
SCREEN_SETTINGS = 'ms-settings:privacy-graphicscapturewithoutborder'
CONSENT_ROOT = (r'Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager'
                r'\ConsentStore\graphicsCaptureWithoutBorder')
CHATGPT_PACKAGE = 'OpenAI.Codex_2p2nqsd0c76g0'
APP_FILES = (
    'app.js', 'capture_status.py', 'crash_log.py', 'index.html', 'Install-Recovery.ps1',
    'mark.svg', 'mic_setup.py', 'mic.js', 'MicSetup.cs', 'panel.py', 'reader.js',
    'remote_keys.py', 'reply_ocr.py', 'reply_reader.py', 'requirements.txt', 'server.py',
    'Setup-RustDesk-Recovery.ps1', 'Skydive.ico', 'SkydiveMic.cs', 'speaker_feed.py',
    'speaker.js', 'Start-Skydive.cmd', 'style.css', 'supervisor.py', 'voice_start.py',
    'win_audio.py', 'win_desktop.py', 'win_loopback.py', 'win_tray.py', 'README.md',
    'USER-GUIDE.md', 'WINDOWS-RECOVERY.md', 'SECURITY.md', 'LICENSE',
)


def source_check(root=ROOT):
    for name in APP_FILES:
        p = root / name
        if not p.is_file() or p.is_symlink():
            raise RuntimeError(f'Missing or unexpected source file: {name}')


def check_destination(state):
    # Do not replace an existing prototype, user's pairing or previous install.
    if state.exists() and any(state.iterdir()):
        raise RuntimeError('An existing Skydive Remote installation or state was found. '
                           'This first-release installer will not modify it. See README for manual upgrades.')


def _read_consent(hive, key):
    """Read only; missing keys and inaccessible/unknown values are not approvals."""
    import winreg
    try:
        with winreg.OpenKey(hive, key, 0, winreg.KEY_READ) as handle:
            value, kind = winreg.QueryValueEx(handle, 'Value')
        return value if kind == winreg.REG_SZ and value in ('Allow', 'Deny', 'Prompt') else None
    except OSError:
        return None


def screen_permission_status(read=None):
    """Best-effort check of the current Windows user's native ChatGPT consent."""
    if sys.platform != 'win32':
        return 'unknown'
    import winreg
    read = read or _read_consent
    machine = read(winreg.HKEY_LOCAL_MACHINE, CONSENT_ROOT)
    user = read(winreg.HKEY_CURRENT_USER, CONSENT_ROOT)
    app = read(winreg.HKEY_CURRENT_USER, CONSENT_ROOT + '\\' + CHATGPT_PACKAGE)
    if 'Deny' in (machine, user) or app == 'Deny':
        return 'off'
    if app == 'Prompt':
        return 'prompt'
    if machine == user == app == 'Allow':
        return 'allowed'
    return 'unknown'


def report_screen_permission(status):
    messages = {
        'allowed': 'ChatGPT screenshot-border consent appears enabled. Verify native Skydive setup locally.',
        'off': 'ChatGPT screenshot-border permission appears disabled.',
        'prompt': 'ChatGPT screenshot-border permission is still awaiting approval.',
        'unknown': 'ChatGPT screenshot-border permission could not be verified (app not yet set up, different Windows version, or inaccessible setting).',
    }
    print(messages[status])


def prompt_screen_permission():
    """Optional local handoff: never write registry/policy or approve consent."""
    status = screen_permission_status()
    report_screen_permission(status)
    if status == 'allowed':
        return
    print('For native Skydive setup, open Settings > Privacy & security > Screenshot borders.')
    print('Under Let apps turn off the screenshot border, check the individual ChatGPT switch.')
    print('Enabling it permits ChatGPT to capture without the usual visible screenshot border.')
    print('Approve only if you consent. Do not change other apps or administrator-managed policies.')
    print('If ChatGPT is not listed, install/sign in to ChatGPT, open Skydive, and check again later.')
    if input('Open Windows Screenshot borders settings now? [y/N] ').strip().lower() != 'y':
        print('Skipped. Installation can continue; see README before using native Skydive.')
        return
    try:
        os.startfile(SCREEN_SETTINGS)
    except OSError:
        print('Settings could not open automatically. Search Windows Settings for Screenshot borders.')
        return
    input('Review/approve in Windows Settings yourself, then return here and press Enter to recheck (or continue without approval). ')
    status = screen_permission_status()
    report_screen_permission(status)
    if status != 'allowed':
        print('Setup can continue; complete native Skydive permissions later if needed.')


def shortcuts(app, pyw, startup):
    # Use Windows Known Folder locations (including redirected Desktop); no policy changes.
    command = r'''
$ErrorActionPreference='Stop'
$w=New-Object -ComObject WScript.Shell
$app=$env:SKY_SETUP_APP
$target=$env:SKY_SETUP_PYW
$dest=@(@{Folder=[Environment]::GetFolderPath('Desktop');Args=''},@{Folder=[Environment]::GetFolderPath('Programs');Args=''})
if($env:SKY_SETUP_STARTUP -eq '1'){$dest+=@{Folder=[Environment]::GetFolderPath('Startup');Args=' --startup'}}
foreach($d in $dest){$p=Join-Path $d.Folder 'Skydive Remote Community.lnk'; if(Test-Path $p){throw 'An existing shortcut was found; no overwrite attempted.'}}
foreach($d in $dest){
 $p=Join-Path $d.Folder 'Skydive Remote Community.lnk'; $s=$w.CreateShortcut($p)
 $s.TargetPath=$target; $s.Arguments='-B "'+(Join-Path $app 'supervisor.py')+'"'+$d.Args
 $s.WorkingDirectory=$app; $s.IconLocation=Join-Path $app 'Skydive.ico'; $s.Description='Skydive Remote Community'; $s.Save()
}
'''
    env = dict(os.environ, SKY_SETUP_APP=str(app), SKY_SETUP_PYW=str(pyw),
               SKY_SETUP_STARTUP='1' if startup else '0')
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                   env=env, check=True)


def install():
    if sys.platform != 'win32' or struct.calcsize('P') != 8 or sys.version_info[:2] != (3, 11):
        raise RuntimeError('Use Windows x64 with 64-bit Python 3.11.')
    if ctypes.windll.shell32.IsUserAnAdmin():
        raise RuntimeError('Close this window and run the installer as a standard user, not Administrator.')
    source_check()
    state = Path(os.environ['LOCALAPPDATA']) / 'SkydiveRemote'
    check_destination(state)
    expected = Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'Python' / 'Python311' / 'python.exe'
    if Path(sys.executable).resolve() != expected.resolve():
        raise RuntimeError('Use the standard per-user Python 3.11 installation.')
    print('Setup installs the application for this Windows account and downloads Python libraries from PyPI.')
    print('Tailscale, VB-CABLE and RustDesk are separate optional/manual steps; no firewall rules will be changed.')
    if input('Continue? [y/N] ').strip().lower() != 'y':
        print('Cancelled. Nothing installed.'); return
    prompt_screen_permission()
    startup = input('Start Skydive Remote automatically after Windows sign-in? [y/N] ').strip().lower() == 'y'
    # Stage all files and packages before publishing them to the final path.
    with tempfile.TemporaryDirectory(prefix='SkydiveCommunity-', dir=state.parent) as folder:
        stage = Path(folder)
        app = stage / 'app'; app.mkdir()
        for name in APP_FILES:
            shutil.copyfile(ROOT / name, app / name)
        subprocess.run([str(expected), '-m', 'pip', 'install', '--disable-pip-version-check',
                        '--only-binary=:all:', '--index-url', 'https://pypi.org/simple',
                        '--target', str(stage / 'packages'), '-r', str(app / 'requirements.txt')], check=True)
        env = dict(os.environ, PYTHONPATH=str(stage / 'packages'))
        subprocess.run([str(expected), '-B', '-c', 'import aiohttp, qrcode, PIL, tkinter, webauthn'], env=env, check=True)
        check_destination(state)
        state.mkdir(exist_ok=True)
        shutil.move(str(app), str(state / 'app'))
        shutil.move(str(stage / 'packages'), str(state / 'packages'))
    installed = state / 'app'
    try:
        shortcuts(installed, expected.with_name('pythonw.exe'), startup)
    except subprocess.CalledProcessError:
        print('Files were installed, but Windows could not create shortcuts. Open the installed Start-Skydive.cmd manually.')
    print('Installed at:', installed)
    print('Next: install and sign in to Tailscale on both devices, enable tailnet HTTPS if prompted, and configure Skydive on this PC.')
    print('For voice: install VB-CABLE from its official vendor and select CABLE Output as the microphone. See README.md.')
    if input('Launch Skydive Remote now? [y/N] ').strip().lower() == 'y':
        subprocess.Popen([str(expected.with_name('pythonw.exe')), '-B', str(installed / 'supervisor.py')],
                         cwd=installed, creationflags=subprocess.CREATE_NO_WINDOW)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--check', action='store_true', help='Validate source manifest without installing anything')
    options.add_argument('--check-screen-permission', action='store_true', help='Report Windows screenshot-border consent without changing anything')
    args = parser.parse_args()
    try:
        if args.check:
            source_check(); print('Source manifest passed. No installation performed.')
        elif args.check_screen_permission:
            report_screen_permission(screen_permission_status())
        else:
            install()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(f'Setup stopped: {exc}', file=sys.stderr)
        sys.exit(1)
