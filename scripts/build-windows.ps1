$ErrorActionPreference = 'Stop'
$taskProject = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$taskDist = [IO.Path]::GetFullPath((Join-Path $taskProject 'dist\FurDLP-Studio-3'))
$taskBuild = [IO.Path]::GetFullPath((Join-Path $taskProject 'build\package-v3'))
foreach ($taskTarget in @($taskDist, $taskBuild)) {
    if (-not $taskTarget.StartsWith($taskProject + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Build output must stay inside the project.'
    }
    if ((Test-Path -LiteralPath $taskTarget) -and ((Get-Item -LiteralPath $taskTarget).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Refusing to package through a reparse point.'
    }
}
Set-Location -LiteralPath $taskProject
$taskPython = Join-Path $taskProject '.venv\Scripts\python.exe'
$taskEntry = Join-Path $taskProject 'src\furdlp\studio_entry.py'
$sourcePath = Join-Path $taskProject 'src'
if (-not (Test-Path -LiteralPath 'FurDLP-Studio.html')) { throw 'Build the standalone studio first.' }
& $taskPython -m PyInstaller --noconfirm --windowed --onedir --name FurDLP-Studio-3 --paths $sourcePath --workpath $taskBuild --specpath $taskBuild --collect-submodules trimesh $taskEntry
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
Rename-Item -LiteralPath (Join-Path $taskDist 'FurDLP-Studio-3.exe') -NewName 'FurDLP-Studio.exe'
foreach ($taskFile in @('FurDLP-Studio.html','launch-panel-demo.cmd','launch-axis-demo.cmd','launch-classic.cmd','AUTHORS.md')) {
    Copy-Item -LiteralPath $taskFile -Destination $taskDist
}
$samplePath = Join-Path $taskDist 'examples'
[void][IO.Directory]::CreateDirectory($samplePath)
foreach ($sampleFile in @('demo.stl','DEMO.FDP','Helix.stl','Helix.FDP','demo-job')) {
    Copy-Item -LiteralPath (Join-Path 'examples' $sampleFile) -Destination $samplePath -Recurse
}
$taskReport = Join-Path $taskProject 'output\frozen-smoke.json'
$taskModel = Join-Path $samplePath 'demo.stl'
$taskExecutable = Join-Path $taskDist 'FurDLP-Studio.exe'
$taskProcess = Start-Process -FilePath $taskExecutable -ArgumentList @('--self-test', ('"' + $taskReport + '"'), '--model', ('"' + $taskModel + '"')) -Wait -PassThru -WindowStyle Hidden
if ($taskProcess.ExitCode -ne 0) { throw ('Packaged runtime check failed; inspect ' + $taskReport) }
$taskResult = Get-Content -LiteralPath $taskReport -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $taskResult.passed -or ($taskResult.panel_layers -ne 20) -or ($taskResult.axis_demo -ne 'homed')) { throw 'Packaged runtime self-test did not pass.' }
Write-Output ('Windows application built and checked: ' + $taskExecutable)
