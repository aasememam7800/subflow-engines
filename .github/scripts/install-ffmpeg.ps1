# Puts a pinned, hash-checked FFmpeg on PATH for this job.
#
# FFmpeg is not on the windows-latest image, so it is fetched here. Two sources
# are pinned, tried in order, because the primary host answers 503 under load
# and a red job caused by a third-party site is not a fact about these engines.
#
# They are two different distributions of FFmpeg 9.1, not one build served
# twice: the primary is gyan.dev's "essentials" build, the fallback is an
# FFmpeg-Builds "gpl" build of the 9.1 branch. Their sizes differ and each is
# pinned by its own hash, so a test that passes on one and fails on the other
# depends on the distribution, not on the program.
#
# A download that never completed and a file that arrived and was wrong are two
# different facts, and the log says which one happened.
$ErrorActionPreference = 'Stop'

$sources = @(
  @{ Name = 'gyan.dev 9.1 essentials'; Url = $env:FFMPEG_URL; Sha = $env:FFMPEG_SHA256 },
  @{ Name = 'FFmpeg-Builds 9.1 gpl'; Url = $env:FFMPEG_FALLBACK_URL; Sha = $env:FFMPEG_FALLBACK_SHA256 }
)

$zip = Join-Path $env:RUNNER_TEMP 'ffmpeg.zip'
$used = $null
$tried = @()

foreach ($source in $sources) {
  Write-Host "trying $($source.Name)"
  try {
    Invoke-WebRequest -Uri $source.Url -OutFile $zip -UseBasicParsing -TimeoutSec 300
  } catch {
    Write-Host "download-failed from $($source.Name): $($_.Exception.Message)"
    $tried += "$($source.Name)=download-failed"
    continue
  }
  $actual = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
  if ($actual -ne $source.Sha.ToLower()) {
    Write-Host "hash-mismatch from $($source.Name): got $actual, expected $($source.Sha.ToLower())"
    Remove-Item $zip -Force
    $tried += "$($source.Name)=hash-mismatch"
    continue
  }
  $used = $source.Name
  $tried += "$($source.Name)=verified"
  break
}

Write-Host ("ffmpeg sources: " + ($tried -join ' '))
if (-not $used) {
  Write-Error 'no ffmpeg source could be downloaded and verified; refusing to run the tests without a known binary'
  exit 1
}

$unpacked = Join-Path $env:RUNNER_TEMP 'ffmpeg-unpacked'
Expand-Archive $zip -DestinationPath $unpacked -Force
$ffmpeg = Get-ChildItem -Path $unpacked -Recurse -File -Filter ffmpeg.exe | Select-Object -First 1
$ffprobe = Get-ChildItem -Path $unpacked -Recurse -File -Filter ffprobe.exe | Select-Object -First 1
if (-not $ffmpeg -or -not $ffprobe) {
  Write-Error 'the archive had no ffmpeg.exe/ffprobe.exe'
  exit 1
}

$bin = Join-Path $env:GITHUB_WORKSPACE 'ffmpeg-bin'
New-Item -ItemType Directory -Force -Path $bin | Out-Null
Copy-Item $ffmpeg.FullName (Join-Path $bin 'ffmpeg.exe')
Copy-Item $ffprobe.FullName (Join-Path $bin 'ffprobe.exe')
Add-Content -Path $env:GITHUB_PATH -Value $bin
Remove-Item $zip -Force

& (Join-Path $bin 'ffmpeg.exe') -version | Select-Object -First 1
& (Join-Path $bin 'ffprobe.exe') -version | Select-Object -First 1
Write-Host "ffmpeg came from $used"
