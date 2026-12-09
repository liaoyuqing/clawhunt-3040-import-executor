# Render the AC status card to a PNG using Windows GDI+ (no third-party dependency).
$ErrorActionPreference = "Stop"

$log = Join-Path $PSScriptRoot "../docs/checks/ac-states.log"
$out = Join-Path $PSScriptRoot "../docs/screenshots/ac-states.png"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $out) | Out-Null

Add-Type -AssemblyName System.Drawing

$families = [System.Drawing.FontFamily]::Families | ForEach-Object { $_.Name }
$fontName = "Microsoft YaHei"
if ($families -notcontains $fontName) { $fontName = "SimSun" }
if ($families -notcontains $fontName) { $fontName = "Arial" }
Write-Output "FONT=$fontName"

$lines = @(Get-Content -LiteralPath $log -Encoding UTF8) | Where-Object { $_ -ne "" }

$titleFont = New-Object System.Drawing.Font($fontName, 18, [System.Drawing.FontStyle]::Bold)
$bodyFont = New-Object System.Drawing.Font($fontName, 12, [System.Drawing.FontStyle]::Regular)
$lineHeight = 24
$probe = New-Object System.Drawing.Bitmap(10, 10)
$pg = [System.Drawing.Graphics]::FromImage($probe)
$maxWidth = 900
foreach ($line in $lines) {
    $size = $pg.MeasureString([string]$line, $bodyFont)
    if ($size.Width -gt $maxWidth) { $maxWidth = $size.Width }
}
$pg.Dispose()
$probe.Dispose()
$width = [int][Math]::Min(3200, [Math]::Max(1220, $maxWidth + 70))
$top = 80
$height = $top + ($lines.Count * $lineHeight) + 60

$bmp = New-Object System.Drawing.Bitmap($width, $height)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.Clear([System.Drawing.Color]::White)
$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAlias

$brush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(30, 30, 30))
$g.DrawString("AC status card - order 3040 - formal import executor", $titleFont, $brush, 30, 22)

$y = $top
foreach ($line in $lines) {
    $g.DrawString([string]$line, $bodyFont, $brush, 30, [float]$y)
    $y += $lineHeight
}

$bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose()
$bmp.Dispose()
Write-Output "WROTE $out"
Write-Output "LINES=$($lines.Count) HEIGHT=$height"