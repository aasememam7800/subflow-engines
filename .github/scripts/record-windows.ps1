# Prints the Windows facts this run got, so a failure can be read against them.
#
# Nothing here fails the job. Neither engine opens a window or plays audio: both
# render to files through ffmpeg, so a runner with no screen and no sound device
# is not a defect for these pieces. The record is printed anyway, because the
# day a piece does need a display or a device, this is where it shows - and
# because a job that silently ran somewhere other than Windows should be
# visible rather than assumed.
$ErrorActionPreference = 'Continue'

Write-Host ("os: " + [System.Environment]::OSVersion.VersionString)
Write-Host ("runner image: " + $env:ImageOS + " " + $env:ImageVersion)
Write-Host ("head: " + $env:GITHUB_SHA)

python -c "import sys, platform; print('python:', sys.version.replace(chr(10), ' ')); print('filesystem encoding:', sys.getfilesystemencoding()); print('stdout encoding:', sys.stdout.encoding)"
python -c "import ctypes; print('console output code page:', ctypes.windll.kernel32.GetConsoleOutputCP()); print('console input code page:', ctypes.windll.kernel32.GetConsoleCP())"
python -c "import asyncio; print('event loop policy:', type(asyncio.get_event_loop_policy()).__name__)"

ffmpeg -version | Select-Object -First 1
ffprobe -version | Select-Object -First 1

try {
  Add-Type -AssemblyName System.Windows.Forms
  $screens = [System.Windows.Forms.Screen]::AllScreens
  Write-Host ("screens: " + $screens.Count + " primary=" + $screens[0].Bounds)
} catch {
  Write-Host ("screens: could not be read (" + $_.Exception.Message + ")")
}

try {
  $sound = @(Get-CimInstance Win32_SoundDevice -ErrorAction Stop)
  Write-Host ("sound devices: " + $sound.Count)
  foreach ($device in $sound) { Write-Host ("  " + $device.Name + " [" + $device.Status + "]") }
} catch {
  Write-Host ("sound devices: could not be read (" + $_.Exception.Message + ")")
}
