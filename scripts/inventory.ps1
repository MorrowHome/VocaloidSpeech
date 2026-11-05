param(
    [string]$EngineDir = 'D:\POCALOID5ESV\Editor',
    [string]$VoiceRoot = 'E:\VocaloidLib',
    [string]$OutputPath = (Join-Path $PSScriptRoot '..\outputs\installation.json')
)

$ErrorActionPreference = 'Stop'
$engineFiles = foreach ($name in @('vdm.dll', 'vsm.dll', 'dse.dll', 'DSE_DFT.dll', 'VOCALOID5.dll', 'VOCALOID6Plugin.dll')) {
    $path = Join-Path $EngineDir $name
    $file = Get-Item -LiteralPath $path
    $signature = Get-AuthenticodeSignature -LiteralPath $path
    [ordered]@{
        path = $file.FullName
        version = $file.VersionInfo.FileVersion
        bytes = $file.Length
        sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
        authenticode_status = $signature.Status.ToString()
        signer = $signature.SignerCertificate.Subject
    }
}

# Read only installation paths and product names. Do not read KEYS or serials.
$registry = foreach ($root in @(
    'HKLM:\SOFTWARE\WOW6432Node\VOCALOID3\DATABASE',
    'HKLM:\SOFTWARE\WOW6432Node\VOCALOID4\DATABASE',
    'HKLM:\SOFTWARE\VOCALOID5\Voice\Components',
    'HKLM:\SOFTWARE\VOCALOID6\Voice\Components'
)) {
    if (Test-Path -LiteralPath $root) {
        $components = @(Get-ChildItem -LiteralPath $root | ForEach-Object {
            $properties = Get-ItemProperty -LiteralPath $_.PSPath
            [ordered]@{ id = $_.PSChildName; name = $properties.NAME; path = $properties.PATH }
        })
        [ordered]@{ key = $root; exists = $true; components = $components }
    } else {
        [ordered]@{ key = $root; exists = $false; components = @() }
    }
}
$voiceFiles = @(Get-ChildItem -LiteralPath $VoiceRoot -Recurse -File | Where-Object {
    $_.Extension -in @('.ddb', '.ddi', '.vvd')
} | ForEach-Object { [ordered]@{ path = $_.FullName; bytes = $_.Length } })
$editors = @(Get-Process | Where-Object { $_.ProcessName -match '^VOCALOID[456]$' } |
    ForEach-Object { [ordered]@{ name = $_.ProcessName; pid = $_.Id; window_title = $_.MainWindowTitle } })

$report = [ordered]@{
    captured_utc = [DateTime]::UtcNow.ToString('o')
    engine_files = @($engineFiles)
    registry = @($registry)
    voice_files = $voiceFiles
    editor_processes_at_capture = $editors
    retail_environment_verified = $false
    notes = @('DDB files are inventoried by path/size only; no reference hashes are available.',
        'Authenticode validates engine binaries, not voicebank provenance or usage rights.')
}
$absoluteOutput = [IO.Path]::GetFullPath($OutputPath)
[IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($absoluteOutput)) | Out-Null
$report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $absoluteOutput -Encoding utf8
Write-Output $absoluteOutput
