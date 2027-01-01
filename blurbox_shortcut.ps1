# Create blurbox.lnk next to blurbox.py: a shortcut that
# starts the GUI through uvw.exe (uv's windowless launcher), so no console
# window appears, unlike a .bat. Drag a video or a project onto the
# shortcut to open it. Rerun after reinstalling uv or moving this folder,
# since a shortcut and the file type store absolute paths.
#
# Usage:
#   .\blurbox_shortcut.ps1                 # shortcut in this folder
#   .\blurbox_shortcut.ps1 -Desktop        # also one on the Desktop
#   .\blurbox_shortcut.ps1 -StartMenu      # also one in the Start menu
#   .\blurbox_shortcut.ps1 -FileType       # also open .blurbox projects with a double click
#   .\blurbox_shortcut.ps1 -Gpu            # with onnxruntime-directml, as blurbox[gpu], so the
#                                          # detections' Graphics card switch works

param([switch]$Desktop, [switch]$StartMenu, [switch]$FileType, [switch]$Gpu)

$ErrorActionPreference = "Stop"

$uvw = (Get-Command uvw.exe -ErrorAction SilentlyContinue).Source
if (-not $uvw) { throw "uvw.exe not found on PATH: install uv first (https://docs.astral.sh/uv/)." }
$script = Join-Path $PSScriptRoot "blurbox.py"
if (-not (Test-Path $script)) { throw "Not found: $script" }
$icon = Join-Path $PSScriptRoot "docs\logo.ico"
# The script's own environment lacks blurbox[gpu]'s onnxruntime: -Gpu adds it,
# with Python 3.14, since onnxruntime-directml does not support 3.15 yet
$with = if ($Gpu) { "--python 3.14 --with onnxruntime-directml " } else { "" }

$targets = @(Join-Path $PSScriptRoot "blurbox.lnk")
if ($Desktop) {
    $targets += Join-Path ([Environment]::GetFolderPath("Desktop")) "Blurbox.lnk"
}
if ($StartMenu) {
    # The user's own Start menu folder: no administrator rights needed
    $targets += Join-Path ([Environment]::GetFolderPath("Programs")) "Blurbox.lnk"
}

$shell = New-Object -ComObject WScript.Shell
foreach ($lnk in $targets) {
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $uvw
    $s.Arguments = "run $with--gui-script `"$script`""
    $s.WorkingDirectory = $PSScriptRoot
    if (Test-Path $icon) { $s.IconLocation = "$icon,0" }
    $s.Description = "Cover part of a video (black box, blur, pixelate) with ffmpeg"
    $s.Save()
    Write-Host "Created: $lnk"
}

if ($FileType) {
    # The user's own file types: no administrator rights needed
    $classes = "HKCU:\Software\Classes"
    $progId = "Blurbox.Project"
    New-Item -Force -Path "$classes\.blurbox" -Value $progId | Out-Null
    New-Item -Force -Path "$classes\$progId" -Value "Blurbox project" | Out-Null
    if (Test-Path $icon) {
        New-Item -Force -Path "$classes\$progId\DefaultIcon" -Value "`"$icon`",0" | Out-Null
    }
    New-Item -Force -Path "$classes\$progId\shell\open\command" `
        -Value "`"$uvw`" run $with--gui-script `"$script`" `"%1`"" | Out-Null
    # Tell Explorer, so the icon and the double click work without a restart
    Add-Type -Namespace Win32 -Name Shell -MemberDefinition `
        '[DllImport("shell32.dll")] public static extern void SHChangeNotify(int e, uint f, IntPtr a, IntPtr b);'
    [Win32.Shell]::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero)
    Write-Host "Registered: .blurbox files open with $script"
    $choice = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.blurbox\UserChoice"
    if (Test-Path $choice) {
        Write-Warning ("An earlier 'Open with' choice for .blurbox wins over this: change it in " +
                       "Settings, Apps, Default apps, Choose defaults by file type.")
    }
}
