@echo off
setlocal DisableDelayedExpansion
set "MH_SELF=%~f0"
set "MH_ROOT=%~dp0."
title Mongrel Hub Setup

rem Always run from the extracted folder. pushd also supports UNC shares.
pushd "%~dp0"
if errorlevel 1 goto bad_folder

for %%F in (install.py setup.py main.py requirements.txt) do (
  if not exist "%%F" goto incomplete
)
if not exist "modules" goto incomplete
if not exist "static\index.html" goto incomplete

set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONUTF8=1"
set "MH_FORCE_COMPAT="
set "MH_LAUNCH="
if /I "%~1"=="--launch" set "MH_LAUNCH=1"
set "MH_CONSOLE="
if /I "%~1"=="--console" set "MH_CONSOLE=1"
set "MH_SECOND="
if /I "%~1"=="--second-screen" set "MH_SECOND=1"
set "MH_SECOND_VIEW=%~2"
set "MH_INSTALL_SECOND="
if /I "%~1"=="--install-second-screen" set "MH_INSTALL_SECOND=1"
set "MH_SECOND_HUB=%~2"
set "MH_TEMP=%TEMP%"
if not defined MH_TEMP set "MH_TEMP=%LOCALAPPDATA%\Temp"
set "MH_HANDOFF=%MH_TEMP%\mongrel-handoff-%RANDOM%-%RANDOM%-%RANDOM%.tmp"
if exist "%MH_HANDOFF%" del /q "%MH_HANDOFF%" >nul 2>&1

set "MH_PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe" set "MH_PS=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%MH_PS%" goto fallback

rem Inline command avoids executing a separate .ps1 file under the default execution policy.
"%MH_PS%" -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$s=[IO.File]::ReadAllText($env:MH_SELF); $m=[string]([char]35)+' BEGIN-MONGREL-POWERSHELL'; $i=$s.LastIndexOf($m); & ([scriptblock]::Create($s.Substring($i)))"
set "MH_RC=%ERRORLEVEL%"
if exist "%MH_HANDOFF%" goto handed_off
goto fallback

:handed_off
del /q "%MH_HANDOFF%" >nul 2>&1
goto finish

:fallback
rem Fallback when PowerShell is unavailable or blocked by policy.
echo Looking for an installed Python...
set "MH_PY="
call :try_python "%CD%\venv\Scripts\python.exe"
call :try_python "%LOCALAPPDATA%\MongrelHub\Python313\python.exe"
for %%V in (313 312 311 314 310) do (
  call :try_python "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
  call :try_python "%ProgramFiles%\Python%%V\python.exe"
)
for %%V in (3.13 3.12 3.11 3.14 3.10) do call :try_launcher %%V
for /f "delims=" %%P in ('where python.exe python3.exe 2^>nul') do call :try_path "%%P"
if not defined MH_PY goto no_python
set "MH_SCRIPT=install.py"
if defined MH_LAUNCH set "MH_SCRIPT=launcher.py"
if defined MH_CONSOLE set "MH_SCRIPT=main.py"
if defined MH_SECOND goto second_launch_fallback
if defined MH_INSTALL_SECOND goto second_fallback
"%MH_PY%" "%CD%\%MH_SCRIPT%"
set "MH_RC=%ERRORLEVEL%"
goto finish

:second_launch_fallback
if defined MH_SECOND_VIEW goto second_launch_view
"%MH_PY%" "%CD%\launcher.py" --second-screen
set "MH_RC=%ERRORLEVEL%"
goto finish
:second_launch_view
"%MH_PY%" "%CD%\launcher.py" --second-screen %MH_SECOND_VIEW%
set "MH_RC=%ERRORLEVEL%"
goto finish
:second_fallback
if defined MH_SECOND_HUB goto second_fallback_hub
"%MH_PY%" "%CD%\setup.py" --second-screen
set "MH_RC=%ERRORLEVEL%"
goto finish
:second_fallback_hub
"%MH_PY%" "%CD%\setup.py" --second-screen --hub "%MH_SECOND_HUB%"
set "MH_RC=%ERRORLEVEL%"
goto finish

:try_launcher
if defined MH_PY exit /b 0
where py.exe >nul 2>&1
if errorlevel 1 exit /b 0
for /f "delims=" %%P in ('py -%1 -E -c "import sys; print(sys.executable)" 2^>nul') do call :try_python "%%P"
exit /b 0

:try_path
if defined MH_PY exit /b 0
echo("%~1"| "%SystemRoot%\System32\find.exe" /i "\Microsoft\WindowsApps\" >nul
if not errorlevel 1 exit /b 0
call :try_python "%~1"
exit /b 0

:try_python
if defined MH_PY exit /b 0
if not exist "%~1" exit /b 0
"%~1" -E -c "import sys,venv,ensurepip; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if errorlevel 1 exit /b 0
set "MH_PY=%~1"
exit /b 0

:no_python
call :dialog "Mongrel Hub could not find Python 3.10 or newer. The Python download page will now open. Install Python, then double-click Install Mongrel Hub.bat again."
start "" "https://www.python.org/downloads/windows/"
set "MH_RC=1"
goto finish

:incomplete
call :dialog "Some Mongrel Hub files are missing. Right-click the downloaded ZIP file, choose Extract All, and then double-click Install Mongrel Hub.bat in the extracted folder."
set "MH_RC=1"
goto finish

:bad_folder
call :dialog "Mongrel Hub could not open its installation folder. Extract the ZIP file to a folder in your user profile and try again."
set "MH_RC=1"
exit /b 1

:dialog
set "MH_MSG=%~1"
echo %MH_MSG%
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "Add-Type -AssemblyName System.Windows.Forms; [void][System.Windows.Forms.MessageBox]::Show($env:MH_MSG,'Mongrel Hub','OK','Error')" >nul 2>&1
if not errorlevel 1 exit /b 0
rem WSH fallback for machines where PowerShell is blocked.
set "MH_VBS=%TEMP%\mongrel-message-%RANDOM%-%RANDOM%.vbs"
> "%MH_VBS%" echo Dim s: Set s = CreateObject("WScript.Shell"): s.Popup s.Environment("Process")("MH_MSG"), 0, "Mongrel Hub", 48
"%SystemRoot%\System32\wscript.exe" //nologo "%MH_VBS%"
if exist "%MH_VBS%" del /q "%MH_VBS%" >nul 2>&1
exit /b 0

:finish
popd
exit /b %MH_RC%

# BEGIN-MONGREL-POWERSHELL
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = [IO.Path]::GetFullPath($env:MH_ROOT)
$log = Join-Path ([IO.Path]::GetTempPath()) 'MongrelHub-bootstrap.log'
$nl = [Environment]::NewLine

function Write-Log([string]$message) {
    Write-Host $message
    try { [IO.File]::AppendAllText($log, ((Get-Date -Format s) + ' ' + $message + $nl)) } catch {}
}

function Show-Dialog([string]$message, [bool]$question = $false) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $owner = New-Object System.Windows.Forms.Form
        $owner.TopMost = $true
        $owner.ShowInTaskbar = $false
        if ($question) {
            $answer = [System.Windows.Forms.MessageBox]::Show($owner, $message, 'Mongrel Hub', 'YesNo', 'Warning')
            $owner.Dispose()
            return ($answer -eq [System.Windows.Forms.DialogResult]::Yes)
        }
        [void][System.Windows.Forms.MessageBox]::Show($owner, $message, 'Mongrel Hub', 'OK', 'Error')
        $owner.Dispose()
    } catch {
        Write-Host $message
    }
    return $false
}

function Invoke-Bounded([string]$exe, [string]$arguments, [int]$seconds) {
    $p = New-Object System.Diagnostics.Process
    $p.StartInfo.FileName = $exe
    $p.StartInfo.Arguments = $arguments
    $p.StartInfo.UseShellExecute = $false
    $p.StartInfo.CreateNoWindow = $true
    $p.StartInfo.WorkingDirectory = $root
    try {
        [void]$p.Start()
        if (-not $p.WaitForExit($seconds * 1000)) {
            try { $p.Kill() } catch {}
            return 1460
        }
        return $p.ExitCode
    } catch {
        return 1
    } finally {
        $p.Dispose()
    }
}

$probeFile = Join-Path ([IO.Path]::GetTempPath()) ('mongrel-probe-' + [guid]::NewGuid().ToString('N') + '.json')
$env:MH_PROBE_OUT = $probeFile
$probeCode = @'
import os, sys, json, venv, ensurepip, sysconfig, struct
if sys.version_info < (3, 10):
    sys.exit(2)
data = {
    "exe": sys.executable,
    "version": list(sys.version_info[:2]),
    "free": bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    "bits": struct.calcsize("P") * 8,
}
with open(os.environ["MH_PROBE_OUT"], "w", encoding="utf-8") as f:
    json.dump(data, f)
'@
$probe64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($probeCode))
$probeArgs = '-E -c "import base64;exec(base64.b64decode(''' + $probe64 + '''))"'

function Test-Python([string]$exe) {
    if (-not $exe) { return $null }
    try {
        $exe = [Environment]::ExpandEnvironmentVariables($exe.Trim().Trim('"'))
        if (-not [IO.File]::Exists($exe)) { return $null }
        # Generic WindowsApps aliases may only open the Microsoft Store.
        if ($exe -match '(?i)\\Microsoft\\WindowsApps\\(python|python3|py)\.exe$') { return $null }
        if ([IO.File]::Exists($probeFile)) { [IO.File]::Delete($probeFile) }
        $rc = Invoke-Bounded $exe $probeArgs 15
        if ($rc -ne 0 -or -not [IO.File]::Exists($probeFile)) { return $null }
        return ([IO.File]::ReadAllText($probeFile) | ConvertFrom-Json)
    } catch {
        return $null
    }
}

$privatePython = Join-Path $env:LOCALAPPDATA 'MongrelHub\Python313\python.exe'

function Get-Candidates {
    $list = New-Object System.Collections.Generic.List[string]
    $list.Add((Join-Path $root 'venv\Scripts\python.exe'))
    $list.Add($privatePython)

    # PEP 514 registry entries find Python even if Python and py.exe are not on PATH.
    foreach ($hive in @('HKCU:\Software\Python', 'HKLM:\Software\Python', 'HKLM:\Software\WOW6432Node\Python')) {
        try {
            if (Test-Path $hive) {
                foreach ($company in @(Get-ChildItem -LiteralPath $hive -ErrorAction SilentlyContinue)) {
                    foreach ($tag in @(Get-ChildItem -LiteralPath $company.PSPath -ErrorAction SilentlyContinue)) {
                        try {
                            $ip = Get-Item -LiteralPath (Join-Path $tag.PSPath 'InstallPath') -ErrorAction Stop
                            $exe = $ip.GetValue('ExecutablePath')
                            if ($exe) { $list.Add([string]$exe) }
                            $dir = $ip.GetValue('')
                            if ($dir) { $list.Add((Join-Path ([string]$dir) 'python.exe')) }
                        } catch {}
                    }
                }
            }
        } catch {}
    }

    $bases = @((Join-Path $env:LOCALAPPDATA 'Programs\Python'), (Join-Path $env:LOCALAPPDATA 'Python'), $env:ProgramFiles, $env:ProgramW6432)
    foreach ($base in $bases) {
        if ($base -and (Test-Path -LiteralPath $base)) {
            try {
                foreach ($d in @(Get-ChildItem -LiteralPath $base -Directory -ErrorAction SilentlyContinue)) {
                    if ($d.Name -match '^(Python|pythoncore-)') {
                        $list.Add((Join-Path $d.FullName 'python.exe'))
                    }
                }
            } catch {}
        }
    }

    # Read current user and machine PATH; a running cmd.exe keeps its old environment.
    $paths = @($env:PATH -split ';')
    foreach ($scope in @('User', 'Machine')) {
        try {
            $v = [Environment]::GetEnvironmentVariable('Path', $scope)
            if ($v) { $paths += @($v -split ';') }
        } catch {}
    }
    $launchers = New-Object System.Collections.Generic.List[string]
    $launchers.Add((Join-Path $env:SystemRoot 'py.exe'))
    $launchers.Add((Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher\py.exe'))
    foreach ($dir in $paths) {
        if (-not $dir) { continue }
        try {
            $clean = [Environment]::ExpandEnvironmentVariables($dir.Trim().Trim('"'))
            foreach ($name in @('python.exe', 'python3.exe')) {
                $list.Add((Join-Path $clean $name))
            }
            $launchers.Add((Join-Path $clean 'py.exe'))
        } catch {}
    }

    # py.exe is optional.
    foreach ($launcher in @($launchers | Select-Object -Unique)) {
        if ($launcher -and [IO.File]::Exists($launcher) -and $launcher -notmatch '(?i)\\Microsoft\\WindowsApps\\') {
            foreach ($v in @('3.13', '3.12', '3.11', '3.14', '3.10')) {
                try {
                    $ErrorActionPreference = 'Continue'
                    $out = & $launcher "-$v" -E -c "import sys; print(sys.executable)" 2>$null
                    if ($LASTEXITCODE -eq 0 -and $out) {
                        $list.Add([string]($out | Select-Object -Last 1))
                    }
                } catch {}
            }
            break
        }
    }
    return $list.ToArray()
}

function Find-Python([bool]$compatibleOnly = $false) {
    $venvPython = Join-Path $root 'venv\Scripts\python.exe'
    if (-not $compatibleOnly) {
        $existing = Test-Python $venvPython
        if ($existing -and -not $existing.free -and $existing.version[0] -eq 3 -and $existing.version[1] -ge 11 -and $existing.version[1] -le 13) {
            return [string]$existing.exe
        }
    }

    $candidates = @(Get-Candidates)
    $ordered = @($candidates | Sort-Object -Property @{Expression = {
        $c = [string]$_
        if ($c -match '(?i)(Python313|pythoncore-3\.13)') { 0 }
        elseif ($c -match '(?i)(Python312|pythoncore-3\.12)') { 1 }
        elseif ($c -match '(?i)(Python311|pythoncore-3\.11)') { 2 }
        else { 3 }
    }})

    $best = $null
    $bestScore = 1000
    $seen = @{}
    foreach ($c in $ordered) {
        $key = ([string]$c).ToLowerInvariant()
        if ($seen.ContainsKey($key)) { continue }
        $seen[$key] = $true
        if ($compatibleOnly -and $key -eq $venvPython.ToLowerInvariant()) { continue }
        $info = Test-Python ([string]$c)
        if (-not $info -or $info.free) { continue }
        $major = [int]$info.version[0]
        $minor = [int]$info.version[1]
        if ($major -ne 3 -or $minor -lt 10) { continue }
        if ($compatibleOnly -and ($minor -lt 11 -or $minor -gt 13)) { continue }
        if ($env:MH_EXCLUDE_PYTHON -and ([string]$info.exe -eq $env:MH_EXCLUDE_PYTHON)) { continue }
        if ($minor -eq 13) { $score = 0 }
        elseif ($minor -eq 12) { $score = 1 }
        elseif ($minor -eq 11) { $score = 2 }
        elseif ($minor -eq 10) { $score = 20 }
        else { $score = 10 + $minor }
        if ([int]$info.bits -ne 64) { $score += 5 }
        if ($score -lt $bestScore) {
            $best = [string]$info.exe
            $bestScore = $score
        }
        if ($bestScore -eq 0) { break }
    }
    return $best
}

function Install-CompatiblePython {
    $tempDir = Join-Path ([IO.Path]::GetTempPath()) ('mongrel-python-' + [guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($tempDir)
    try {
        $arch = $env:PROCESSOR_ARCHITEW6432
        if (-not $arch) { $arch = $env:PROCESSOR_ARCHITECTURE }
        $version = '3.13.15'
        $name = "python-$version-amd64.exe"
        if ($arch -eq 'ARM64') { $name = "python-$version-arm64.exe" }
        elseif ($arch -eq 'x86') { $name = "python-$version.exe" }
        $installer = Join-Path $tempDir $name
        $url = "https://www.python.org/ftp/python/$version/$name"
        try {
            Write-Log 'Downloading Python from python.org. This can take a few minutes...'
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            $proxy = [Net.WebRequest]::DefaultWebProxy
            if ($proxy) { $proxy.Credentials = [Net.CredentialCache]::DefaultNetworkCredentials }
            Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing -TimeoutSec 180

            $sig = Get-AuthenticodeSignature -FilePath $installer
            if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') {
                throw 'The downloaded Python installer does not have a valid Python Software Foundation signature.'
            }
            $target = Split-Path -Parent $privatePython
            $installLog = Join-Path ([IO.Path]::GetTempPath()) 'MongrelHub-python-install.log'
            $arguments = '/quiet /norestart InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_pip=1 Include_tcltk=1 TargetDir="' +
                $target + '" /log "' + $installLog + '"'
            Write-Log 'Installing Python for the current user...'
            $rc = Invoke-Bounded $installer $arguments 600
            Write-Log "Python installer exit code: $rc"
            $info = Test-Python $privatePython
            if ($info) { return [string]$info.exe }
            $found = Find-Python $true
            if ($found) { return $found }
        } catch {
            Write-Log ('Python download or installation failed: ' + $_.Exception.Message)
        }

        $winget = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\winget.exe'
        if (-not [IO.File]::Exists($winget)) {
            $cmd = Get-Command winget.exe -ErrorAction SilentlyContinue
            if ($cmd) { $winget = $cmd.Source } else { $winget = $null }
        }
        if ($winget) {
            Write-Log 'Trying Windows Package Manager (winget)...'
            $rc = Invoke-Bounded $winget 'install --id Python.Python.3.13 --exact --source winget --scope user --silent --accept-package-agreements --accept-source-agreements --disable-interactivity' 600
            Write-Log "winget exit code: $rc"
            $found = Find-Python $true
            if ($found) { return $found }
        }
        return $null
    } finally {
        try { Remove-Item -LiteralPath $tempDir -Recurse -Force -ErrorAction SilentlyContinue } catch {}
    }
}

$exitCode = 1
try {
    Set-Location -LiteralPath $root
    if ($env:MH_FORCE_COMPAT -eq '1') {
        $python = Find-Python $true
        if (-not $python) { $python = Install-CompatiblePython }
        if ($python) {
            [IO.File]::WriteAllText($env:MH_RESULT, $python, (New-Object Text.UTF8Encoding($false)))
            $exitCode = 0
        }
    } else {
        Write-Log 'Checking for Python...'
        $python = Find-Python $false
        if (-not $python) {
            Write-Log 'No suitable Python installation was found.'
            $python = Install-CompatiblePython
        }
        if (-not $python) {
            [IO.File]::WriteAllText($env:MH_HANDOFF, 'failed')
            $message = 'Mongrel Hub needs Python 3.10 or newer and could not install it automatically.' + $nl + $nl +
                'Check your internet connection and double-click Install Mongrel Hub.bat again.' + $nl + $nl +
                'Open the official Python download page now? After installing Python there, double-click the Mongrel Hub installer again.' + $nl + $nl +
                'Log: ' + $log
            if (Show-Dialog $message $true) {
                Start-Process 'https://www.python.org/downloads/windows/'
            }
        } else {
            Write-Log "Using Python: $python"
            [IO.File]::WriteAllText($env:MH_HANDOFF, 'started')
            $errorFlag = Join-Path $root 'data\.windows-error-shown'
            try { if ([IO.File]::Exists($errorFlag)) { [IO.File]::Delete($errorFlag) } } catch {}
            $targetScript = Join-Path $root 'install.py'
            if ($env:MH_LAUNCH -eq '1') { $targetScript = Join-Path $root 'launcher.py' }
            if ($env:MH_CONSOLE -eq '1') { $targetScript = Join-Path $root 'main.py' }
            $secondArgs = @()
            if ($env:MH_SECOND -eq '1') {
                $targetScript = Join-Path $root 'launcher.py'
                $secondArgs = @('--second-screen')
                if ($env:MH_SECOND_VIEW) { $secondArgs += @($env:MH_SECOND_VIEW) }
            }
            if ($env:MH_INSTALL_SECOND -eq '1') {
                $targetScript = Join-Path $root 'setup.py'
                $secondArgs = @('--second-screen')
                if ($env:MH_SECOND_HUB) { $secondArgs += @('--hub', $env:MH_SECOND_HUB) }
            }
            $ErrorActionPreference = 'Continue'
            & $python $targetScript @secondArgs
            $exitCode = $LASTEXITCODE
            if ($null -eq $exitCode) { $exitCode = 1 }
            if ($exitCode -ne 0 -and -not [IO.File]::Exists($errorFlag)) {
                [void](Show-Dialog ('Mongrel Hub could not complete the operation (exit code ' + $exitCode + ').' + $nl + $nl +
                    'Double-click Install Mongrel Hub.bat to try again.' + $nl + $nl +
                    'Logs:' + $nl + $log + $nl + (Join-Path $root 'data\windows-install.log')))
            }
        }
    }
} catch {
    Write-Log ('Setup error: ' + $_.Exception.Message)
    if ($env:MH_FORCE_COMPAT -ne '1') {
        try { [IO.File]::WriteAllText($env:MH_HANDOFF, 'failed') } catch {}
        [void](Show-Dialog ('Mongrel Hub setup failed.' + $nl + $nl + $_.Exception.Message + $nl + $nl + 'Log: ' + $log))
    }
    $exitCode = 1
} finally {
    try { if ([IO.File]::Exists($probeFile)) { [IO.File]::Delete($probeFile) } } catch {}
}
exit $exitCode
