param([string]$AssemblyPath = 'D:\POCALOID5ESV\Editor\VOCALOID6Plugin.dll',
    [string]$Output = (Join-Path $PSScriptRoot '..\fixtures\native_abi_6_1.json'))
$ErrorActionPreference = 'Stop'
# Read type metadata only. No editor App, GUI or engine is instantiated.
$assembly = [Reflection.Assembly]::LoadFile([IO.Path]::GetFullPath($AssemblyPath))
$flags = [Reflection.BindingFlags]'Instance,Public,NonPublic'
$sizeMethod = [Runtime.InteropServices.Marshal].GetMethods() | Where-Object {
    $_.Name -eq 'SizeOf' -and -not $_.IsGenericMethod -and $_.GetParameters().Length -eq 1 -and $_.GetParameters()[0].ParameterType -eq [Type]
} | Select-Object -First 1
$layouts = foreach ($name in @('VSMSequenceData','VSMNoteEvent','VSMNoteExpression','VSMAiNoteExpression')) {
    $type = $assembly.GetType('Yamaha.VOCALOID.VSM.' + $name)
    [ordered]@{ name=$name; size=$sizeMethod.Invoke($null,@($type)); fields=@($type.GetFields($flags) | ForEach-Object {
        [ordered]@{name=$_.Name;offset=[Runtime.InteropServices.Marshal]::OffsetOf($type,$_.Name).ToInt32()}
    })}
}
[ordered]@{source='Metadata and Marshal.OffsetOf, installed VOCALOID6Plugin.dll';assembly_version=$assembly.GetName().Version.ToString();structs=@($layouts)} |
    ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $Output -Encoding utf8
