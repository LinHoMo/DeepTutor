param(
    [Parameter(Mandatory = $true)][string]$InputDir,
    [string]$OutputDir = "",
    [string]$LanguageTag = "zh-Hans-CN"
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.FileAccessMode, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$lang = New-Object Windows.Globalization.Language $LanguageTag
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
if (-not $engine) { throw "Cannot create OCR engine for $LanguageTag" }
Write-Output ("ENGINE " + $engine.RecognizerLanguage.LanguageTag + " maxDim=" + [Windows.Media.Ocr.OcrEngine]::MaxImageDimension)
if (-not $OutputDir) { $OutputDir = $InputDir }
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$files = Get-ChildItem -LiteralPath $InputDir -File | Where-Object { $_.Extension -in '.png', '.jpg', '.jpeg' } | Sort-Object Name
$sw = [Diagnostics.Stopwatch]::StartNew()
$count = 0
foreach ($f in $files) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($f.FullName)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lineTexts = New-Object System.Collections.Generic.List[string]
        foreach ($ln in $res.Lines) { $lineTexts.Add($ln.Text) }
        $text = [string]::Join("`n", $lineTexts.ToArray())
        $outPath = Join-Path $OutputDir ($f.BaseName + ".txt")
        [IO.File]::WriteAllText($outPath, $text, (New-Object System.Text.UTF8Encoding($false)))
        $count++
        Write-Output ("PAGE " + $f.Name + " chars=" + $text.Length + " lines=" + $lineTexts.Count)
    }
    finally {
        $stream.Dispose()
    }
}
$sw.Stop()
Write-Output ("DONE " + $count + " pages in " + [math]::Round($sw.Elapsed.TotalSeconds, 2) + "s")
