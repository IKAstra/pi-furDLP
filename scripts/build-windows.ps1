$ErrorActionPreference = 'Stop'
$taskProject = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$taskDist = [IO.Path]::GetFullPath((Join-Path $taskProject 'dist\FurDLP-Studio'))
$taskBuild = [IO.Path]::GetFullPath((Join-Path $taskProject 'build\FurDLP-Studio'))
foreach ($taskTarget in @($taskDist, $taskBuild)) {
    if (-not $taskTarget.StartsWith($taskProject + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Build output must stay inside the project.'
    }
}
Set-Location -LiteralPath $taskProject
$taskPython = Join-Path $taskProject '.venv\Scripts\python.exe'
& $taskPython -m PyInstaller --noconfirm --windowed --onedir --name FurDLP-Studio --paths src --collect-submodules trimesh src\furdlp\studio_entry.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
$taskReport = Join-Path $taskProject 'output\frozen-smoke.json'
$taskModel = Join-Path $taskProject 'examples\demo.stl'
$taskExecutable = Join-Path $taskDist 'FurDLP-Studio.exe'
$taskProcess = Start-Process -FilePath $taskExecutable -ArgumentList @('--self-test', ('"' + $taskReport + '"'), '--model', ('"' + $taskModel + '"')) -Wait -PassThru -WindowStyle Hidden
if ($taskProcess.ExitCode -ne 0) { throw ('Packaged runtime check failed; inspect ' + $taskReport) }
$taskResult = Get-Content -LiteralPath $taskReport -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $taskResult.passed) { throw 'Packaged runtime self-test did not pass.' }
Write-Output ('Windows application built and checked: ' + $taskExecutable)
