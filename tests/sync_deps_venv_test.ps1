# v1.0.28 check: SYNC_FROM_GITHUB.bat and build.bat install every missing package from requirements.txt with the
# Python that runs the tool (an isolated venv here, qrcode missing), and say clearly when pip cannot (no internet).
# Isolated: a local bare repo stands in for GitHub; HBM_INSTANCE pipe; nothing launched (HBM_NOLAUNCH).
# usage: powershell -File sync_deps_venv_test.ps1 <code_root_with_new_version> <test_dir>
param([string]$Code, [string]$T)
$ErrorActionPreference = 'Continue'
$res = @()
function Check($name, $ok, $ev) { $s = if ($ok) { 'PASS' } else { 'FAIL' }; $script:res += $s; "$s $name :: $ev" }
Remove-Item -Recurse -Force $T -EA SilentlyContinue; New-Item -ItemType Directory -Force $T | Out-Null
$bare = "$T\origin.git"; $work = "$T\work"; $user = "$T\build_src"
git init -q --bare $bare
git clone -q $Code $work 2>$null; cd $work; git checkout -q -B step1-cent-team 504feb4
git remote set-url origin $bare; git push -q origin step1-cent-team 2>$null
git clone -q -b step1-cent-team $bare $user 2>$null
# the new version as one commit on the stand-in GitHub
$changed = git -C $Code status --porcelain --untracked-files=all | % { $_.Substring(3) } | ? { $_ -notmatch '\.b64$|HANDOFF\.md|__pycache__|_cast_debug' }
foreach ($f in $changed) { $d = Split-Path "$work\$f"; New-Item -ItemType Directory -Force $d | Out-Null; Copy-Item "$Code\$f" "$work\$f" -Force }
git -C $work add -A; git -C $work -c user.email=t@t -c user.name=t commit -qm "v1.0.28 test"; git -C $work push -q origin step1-cent-team 2>$null
$new = git -C $work rev-parse HEAD
# isolated venv: no packages at all (qrcode missing, like the user's PC)
python -m venv "$T\venv"
$vpy = "$T\venv\Scripts\python.exe"
& $vpy -m pip show qrcode 2>$null | Out-Null
Check "venv starts WITHOUT qrcode" ($LASTEXITCODE -ne 0) "$vpy"
$env:PATH = "$T\venv\Scripts;" + $env:PATH
$env:HBM_NOPAUSE = '1'; $env:HBM_NOLAUNCH = '1'; $env:HBM_INSTANCE = 'syncv28'
# 1) the user's CURRENT (v1.0.27) SYNC runs (it copies itself to %TEMP%) and updates to v1.0.28
cd $user
$o1 = cmd /c "SYNC_FROM_GITHUB.bat" 2>&1 | Out-String
$head = git -C $user rev-parse HEAD
& $vpy -c "import qrcode, PySide6, psutil, keyring" 2>$null; $imp1 = $LASTEXITCODE
Check "1 v1.0.27 SYNC -> v1.0.28: synced, and every package incl. qrcode installed into the venv" ($head -eq $new -and $imp1 -eq 0 -and $o1 -match 'SYNC SUCCESSFUL') ("head ok=" + ($head -eq $new) + " import rc=$imp1")
$o1 | Set-Content "$T\sync1.log"
# 2) the NEW SYNC, already up to date, qrcode removed again -> it is installed again
& $vpy -m pip uninstall -y -q qrcode 2>$null | Out-Null
$o2 = cmd /c "SYNC_FROM_GITHUB.bat" 2>&1 | Out-String
& $vpy -c "import qrcode" 2>$null; $imp2 = $LASTEXITCODE
Check "2 v1.0.28 SYNC (already latest): missing qrcode installed again, 'Packages OK.'" ($imp2 -eq 0 -and $o2 -match 'Packages OK' -and $o2 -match 'SYNC SUCCESSFUL') "import rc=$imp2"
$o2 | Set-Content "$T\sync2.log"
# 3) no internet (pip may not reach any index): clear failure message, exit code 1
& $vpy -m pip uninstall -y -q qrcode 2>$null | Out-Null
$env:PIP_NO_INDEX = '1'
$o3 = cmd /c "SYNC_FROM_GITHUB.bat" 2>&1 | Out-String; $rc3 = $LASTEXITCODE
Remove-Item Env:PIP_NO_INDEX
Check "3 pip fails (no internet): 'SYNC FAILED: ... pip could not install the missing Python packages - probably no internet', exit 1" ($rc3 -eq 1 -and $o3 -match 'SYNC FAILED: The code is synced, but pip could not install') "rc=$rc3"
$o3 | Set-Content "$T\sync3.log"
# 4) build.bat in the same folder (qrcode still missing): pip install first, then PyInstaller -> dist\HarkBrowserManager.exe
$env:PIP_NO_INDEX = '1'
$o4 = cmd /c "build.bat" 2>&1 | Out-String; $rc4 = $LASTEXITCODE
Remove-Item Env:PIP_NO_INDEX
Check "4 build.bat without internet: 'BUILD FAILED: pip could not install', nothing built, exit 2" ($rc4 -eq 2 -and $o4 -match 'BUILD FAILED: pip could not install' -and -not (Test-Path "$user\dist\HarkBrowserManager.exe")) "rc=$rc4"
$o5 = cmd /c "build.bat" 2>&1 | Out-String; $rc5 = $LASTEXITCODE
& $vpy -c "import qrcode" 2>$null; $imp5 = $LASTEXITCODE
Check "5 build.bat: qrcode installed into the build Python first, EXE built" ($rc5 -eq 0 -and $imp5 -eq 0 -and (Test-Path "$user\dist\HarkBrowserManager.exe")) "rc=$rc5 import rc=$imp5"
$o5 | Set-Content "$T\build.log"
"boot splash in build: " + ($o5 -match 'no boot splash')
"SUMMARY " + ($res | ? { $_ -eq 'PASS' }).Count + " PASS / " + ($res | ? { $_ -eq 'FAIL' }).Count + " FAIL"
